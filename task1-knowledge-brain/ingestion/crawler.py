"""Polite, resumable, idempotent async crawler and indexing pipeline."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import settings
from app.db import Database, utc_now
from app.llm import ClaudeClient
from multimodal.vision import process_article_images
from retrieval.chunker import chunk_article
from retrieval.embeddings import EmbeddingEngine, dumps_vec
from .parser import ParsedArticle, parse_article_html
from .sitemap import SitemapEntry, diff_manifest, fetch_sitemap_entries, normalize_url


TRANSIENT_STATUSES = {429, 500, 502, 503, 504}
PERMANENT_STATUSES = {400, 401, 403, 404, 410, 451}


@dataclass
class IngestionSummary:
    run_id: str
    pages_added: int
    pages_updated: int
    pages_unchanged: int
    pages_removed: int
    pages_failed: int
    duration_ms: float


async def _load_robots(base_url: str, transport: httpx.AsyncBaseTransport | None = None) -> RobotFileParser | None:
    parsed = urlparse(base_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    try:
        async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
            resp = await client.get(robots_url, follow_redirects=True)
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                return rp
    except Exception:
        return None
    return None


def index_parsed_article(
    db: Database,
    embedder: EmbeddingEngine,
    parsed: ParsedArticle,
    *,
    image_records: list[dict] | None = None,
    chunk_strategy: str = "heading_aware",
    force_reprocess: bool = False,
) -> str:
    """Persist a parsed article, its revision history, images, chunks, and embeddings idempotently.

    Returns: 'added' | 'updated' | 'unchanged'
    """
    now = utc_now()
    image_records = image_records or []
    sections_json = json.dumps(
        [{"heading": s.heading, "level": s.level, "blocks": s.blocks} for s in parsed.sections]
    )

    with db.session() as conn:
        existing = conn.execute(
            "SELECT article_id, content_hash, version, title, raw_text, sections_json, is_active FROM articles WHERE url = ?",
            (parsed.url,),
        ).fetchone()

        if (
            existing
            and existing["content_hash"] == parsed.content_hash
            and existing["is_active"] == 1
            and not force_reprocess
        ):
            return "unchanged"

        if existing:
            status_label = "updated"
            new_version = int(existing["version"]) + 1
            conn.execute(
                """
                INSERT INTO article_revisions(article_id, version, title, raw_text, sections_json, content_hash, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    existing["article_id"],
                    existing["version"],
                    existing["title"],
                    existing["raw_text"],
                    existing["sections_json"],
                    existing["content_hash"],
                    now,
                ),
            )
            conn.execute(
                """
                UPDATE articles
                SET title = ?, raw_text = ?, sections_json = ?, last_modified = ?,
                    content_hash = ?, version = ?, is_active = 1, updated_at = ?
                WHERE article_id = ?
                """,
                (
                    parsed.title,
                    parsed.raw_text,
                    sections_json,
                    parsed.last_modified,
                    parsed.content_hash,
                    new_version,
                    now,
                    existing["article_id"],
                ),
            )
            article_id = existing["article_id"]
        else:
            status_label = "added"
            article_id = parsed.article_id
            conn.execute(
                """
                INSERT INTO articles(
                    article_id, url, title, raw_text, sections_json,
                    last_modified, content_hash, version, is_active, ingested_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (
                    article_id,
                    parsed.url,
                    parsed.title,
                    parsed.raw_text,
                    sections_json,
                    parsed.last_modified,
                    parsed.content_hash,
                    now,
                    now,
                ),
            )

        # Clean up old images and chunks idempotently before re-inserting
        conn.execute("DELETE FROM images WHERE article_id = ?", (article_id,))
        conn.execute(
            "DELETE FROM chunks_fts WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE article_id = ?)",
            (article_id,),
        )
        conn.execute("DELETE FROM chunks WHERE article_id = ?", (article_id,))

        for img in image_records:
            conn.execute(
                """
                INSERT INTO images(
                    image_id, article_id, article_url, image_url, local_path,
                    alt_text, section_heading, surrounding_text, position_index,
                    vision_description, uncertain, image_hash, is_active, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    img["image_id"],
                    article_id,
                    parsed.url,
                    img["image_url"],
                    img.get("local_path", ""),
                    img.get("alt_text", ""),
                    img.get("section_heading", ""),
                    img.get("surrounding_text", ""),
                    int(img.get("position_index", 0)),
                    img.get("vision_description", ""),
                    1 if img.get("uncertain") else 0,
                    img.get("image_hash", ""),
                    now,
                ),
            )

    # Chunk and embed outside short DB transaction, then persist atomically
    chunks = chunk_article(parsed, image_records=image_records, strategy=chunk_strategy)
    embeddings = embedder.embed_texts([c.content for c in chunks]) if chunks else []

    with db.session() as conn:
        for chunk, vec in zip(chunks, embeddings):
            conn.execute(
                """
                INSERT INTO chunks(
                    chunk_id, article_id, article_title, url, section_heading,
                    chunk_index, content, chunk_type, image_ids_json, embedding_json,
                    is_active, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    chunk.chunk_id,
                    article_id,
                    chunk.article_title,
                    chunk.url,
                    chunk.section_heading,
                    chunk.chunk_index,
                    chunk.content,
                    chunk.chunk_type,
                    json.dumps(chunk.image_ids),
                    dumps_vec(vec),
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO chunks_fts(chunk_id, article_title, section_heading, content)
                VALUES (?, ?, ?, ?)
                """,
                (chunk.chunk_id, chunk.article_title, chunk.section_heading, chunk.content),
            )

    return status_label


async def run_ingestion_job(
    db: Database,
    embedder: EmbeddingEngine,
    llm_client: ClaudeClient,
    *,
    sitemap_url: str | None = None,
    seed_urls: list[str] | None = None,
    max_pages: int | None = None,
    force_reprocess: bool = False,
    process_images: bool = True,
    chunk_strategy: str = "heading_aware",
    concurrency: int | None = None,
    delay_sec: float | None = None,
    max_retries: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    respect_robots: bool = True,
) -> IngestionSummary:
    """Discover URLs, diff manifest, politely fetch with retries/checkpoints, and index."""
    start = time.perf_counter()
    run_id = "run_" + uuid.uuid4().hex[:12]
    started_at = utc_now()
    concurrency = concurrency or settings.kb_crawl_concurrency
    delay_sec = settings.kb_crawl_delay_sec if delay_sec is None else delay_sec
    max_retries = max_retries or settings.kb_max_retries

    with db.session() as conn:
        conn.execute(
            "INSERT INTO daily_runs(run_id, started_at, status) VALUES (?, ?, 'running')",
            (run_id, started_at),
        )

    pages_added = 0
    pages_updated = 0
    pages_unchanged = 0
    pages_removed = 0
    pages_failed = 0

    try:
        if seed_urls:
            entries = [
                SitemapEntry(url=u)
                for raw in seed_urls
                if (u := normalize_url(raw)) is not None
            ]
            mark_removed = False
        else:
            target_sitemap = sitemap_url or settings.kb_sitemap_url
            allowed_host = urlparse(target_sitemap).netloc
            entries = await fetch_sitemap_entries(
                target_sitemap,
                timeout_sec=settings.kb_request_timeout_sec,
                allowed_host=allowed_host,
                transport=transport,
            )
            article_entries = [e for e in entries if "/articles/" in e.url]
            if article_entries:
                entries = article_entries
            mark_removed = max_pages is None

        if max_pages is not None:
            entries = entries[:max_pages]

        diff = diff_manifest(db, entries, mark_removed=mark_removed)
        pages_removed = len(diff.removed_urls)

        if force_reprocess:
            targets = entries
        else:
            targets = diff.new_urls + diff.changed_urls
            pages_unchanged += len(diff.unchanged_urls)

        robots: RobotFileParser | None = None
        if respect_robots and targets:
            robots = await _load_robots(targets[0].url, transport=transport)

        sem = asyncio.Semaphore(max(1, concurrency))
        lock = asyncio.Lock()

        async with httpx.AsyncClient(
            timeout=settings.kb_request_timeout_sec,
            headers={"User-Agent": "AITechConsultantBot/1.0 (+capstone-knowledge-brain)"},
            transport=transport,
        ) as client:

            async def _process_one(entry: SitemapEntry) -> None:
                nonlocal pages_added, pages_updated, pages_unchanged, pages_failed
                async with sem:
                    if robots and not robots.can_fetch("AITechConsultantBot", entry.url):
                        with db.session() as conn:
                            conn.execute(
                                """
                                UPDATE ingestion_manifest
                                SET status = 'failed', attempts = attempts + 1,
                                    last_error = 'Blocked by robots.txt', updated_at = ?
                                WHERE url = ?
                                """,
                                (utc_now(), entry.url),
                            )
                        async with lock:
                            pages_failed += 1
                        return

                    if delay_sec > 0:
                        await asyncio.sleep(delay_sec)

                    resp: httpx.Response | None = None
                    last_err = ""
                    for attempt in range(max_retries):
                        try:
                            resp = await client.get(entry.url, follow_redirects=True)
                            if resp.status_code in PERMANENT_STATUSES:
                                last_err = f"Permanent HTTP {resp.status_code}"
                                resp = None
                                break
                            if resp.status_code in TRANSIENT_STATUSES:
                                last_err = f"Transient HTTP {resp.status_code}"
                                resp = None
                                if attempt < max_retries - 1:
                                    await asyncio.sleep(0.25 * (2**attempt))
                                continue
                            resp.raise_for_status()
                            break
                        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                            last_err = str(exc)
                            resp = None
                            if attempt < max_retries - 1:
                                await asyncio.sleep(0.25 * (2**attempt))

                    if resp is None:
                        with db.session() as conn:
                            conn.execute(
                                """
                                UPDATE ingestion_manifest
                                SET status = 'failed', attempts = attempts + 1,
                                    last_error = ?, updated_at = ?
                                WHERE url = ?
                                """,
                                (last_err[:500], utc_now(), entry.url),
                            )
                        async with lock:
                            pages_failed += 1
                        return

                    try:
                        parsed = parse_article_html(
                            resp.text, entry.url, last_modified=entry.lastmod
                        )
                        image_records: list[dict] = []
                        if process_images and parsed.images:
                            image_records = await process_article_images(
                                images=parsed.images,
                                article_title=parsed.title,
                                llm_client=llm_client,
                                transport=transport,
                            )

                        outcome = index_parsed_article(
                            db,
                            embedder,
                            parsed,
                            image_records=image_records,
                            chunk_strategy=chunk_strategy,
                            force_reprocess=force_reprocess,
                        )
                        with db.session() as conn:
                            conn.execute(
                                """
                                UPDATE ingestion_manifest
                                SET status = 'completed', content_hash = ?,
                                    last_error = '', attempts = attempts + 1, updated_at = ?
                                WHERE url = ?
                                """,
                                (parsed.content_hash, utc_now(), entry.url),
                            )
                        async with lock:
                            if outcome == "added":
                                pages_added += 1
                            elif outcome == "updated":
                                pages_updated += 1
                            else:
                                pages_unchanged += 1
                    except Exception as exc:
                        with db.session() as conn:
                            conn.execute(
                                """
                                UPDATE ingestion_manifest
                                SET status = 'failed', attempts = attempts + 1,
                                    last_error = ?, updated_at = ?
                                WHERE url = ?
                                """,
                                (str(exc)[:500], utc_now(), entry.url),
                            )
                        async with lock:
                            pages_failed += 1

            await asyncio.gather(*(_process_one(e) for e in targets))

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        with db.session() as conn:
            conn.execute(
                """
                UPDATE daily_runs
                SET finished_at = ?, status = 'completed',
                    pages_added = ?, pages_updated = ?, pages_unchanged = ?,
                    pages_removed = ?, pages_failed = ?, duration_ms = ?
                WHERE run_id = ?
                """,
                (
                    utc_now(),
                    pages_added,
                    pages_updated,
                    pages_unchanged,
                    pages_removed,
                    pages_failed,
                    duration_ms,
                    run_id,
                ),
            )

        return IngestionSummary(
            run_id=run_id,
            pages_added=pages_added,
            pages_updated=pages_updated,
            pages_unchanged=pages_unchanged,
            pages_removed=pages_removed,
            pages_failed=pages_failed,
            duration_ms=duration_ms,
        )
    except Exception as exc:
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        with db.session() as conn:
            conn.execute(
                """
                UPDATE daily_runs
                SET finished_at = ?, status = 'failed', duration_ms = ?, notes = ?
                WHERE run_id = ?
                """,
                (utc_now(), duration_ms, str(exc)[:500], run_id),
            )
        raise
