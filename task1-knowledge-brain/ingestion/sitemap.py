"""XML sitemap parser, URL validator, deduplicator, and manifest diff engine."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse
import xml.etree.ElementTree as ET

import httpx

from app.db import Database, utc_now


@dataclass
class SitemapEntry:
    url: str
    lastmod: str = ""


@dataclass
class ManifestDiff:
    new_urls: list[SitemapEntry]
    changed_urls: list[SitemapEntry]
    unchanged_urls: list[SitemapEntry]
    removed_urls: list[str]


def normalize_url(raw_url: str) -> str | None:
    """Validate and canonicalize a sitemap URL (strip fragments, normalize scheme/host)."""
    raw_url = (raw_url or "").strip()
    if not raw_url:
        return None
    parsed = urlparse(raw_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    clean = parsed._replace(fragment="", scheme=parsed.scheme.lower(), netloc=parsed.netloc.lower())
    path = clean.path.rstrip("/") if clean.path != "/" else "/"
    clean = clean._replace(path=path)
    return urlunparse(clean)


def parse_sitemap_xml(xml_text: str, allowed_host: str | None = None) -> tuple[list[SitemapEntry], list[str]]:
    """Parse either a <urlset> or <sitemapindex> XML string.

    Returns (entries, child_sitemap_urls).
    """
    root = ET.fromstring(xml_text.strip())
    tag = root.tag.split("}")[-1].lower()

    entries: list[SitemapEntry] = []
    child_sitemaps: list[str] = []
    seen_urls: set[str] = set()

    if tag == "sitemapindex":
        for node in root:
            if node.tag.split("}")[-1].lower() != "sitemap":
                continue
            loc = ""
            for child in node:
                if child.tag.split("}")[-1].lower() == "loc" and child.text:
                    loc = child.text.strip()
            norm = normalize_url(loc)
            if norm and norm not in seen_urls:
                seen_urls.add(norm)
                child_sitemaps.append(norm)
        return entries, child_sitemaps

    for node in root:
        if node.tag.split("}")[-1].lower() != "url":
            continue
        loc = ""
        lastmod = ""
        for child in node:
            local = child.tag.split("}")[-1].lower()
            if local == "loc" and child.text:
                loc = child.text.strip()
            elif local == "lastmod" and child.text:
                lastmod = child.text.strip()
        norm = normalize_url(loc)
        if not norm:
            continue
        if allowed_host and urlparse(norm).netloc != allowed_host.lower():
            continue
        if norm not in seen_urls:
            seen_urls.add(norm)
            entries.append(SitemapEntry(url=norm, lastmod=lastmod))

    return entries, child_sitemaps


async def fetch_sitemap_entries(
    sitemap_url: str,
    *,
    timeout_sec: float = 20.0,
    allowed_host: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[SitemapEntry]:
    """Recursively download and parse a sitemap or sitemap index."""
    visited_sitemaps: set[str] = set()
    all_entries: dict[str, SitemapEntry] = {}

    async def _walk(url: str, client: httpx.AsyncClient) -> None:
        if url in visited_sitemaps:
            return
        visited_sitemaps.add(url)
        resp = await client.get(url, follow_redirects=True)
        resp.raise_for_status()
        entries, children = parse_sitemap_xml(resp.text, allowed_host=allowed_host)
        for entry in entries:
            all_entries.setdefault(entry.url, entry)
        for child_url in children:
            await _walk(child_url, client)

    async with httpx.AsyncClient(
        timeout=timeout_sec,
        headers={"User-Agent": "AITechConsultantBot/1.0 (+capstone-knowledge-brain)"},
        transport=transport,
    ) as client:
        await _walk(sitemap_url, client)

    return list(all_entries.values())


def diff_manifest(db: Database, entries: list[SitemapEntry], *, mark_removed: bool = True) -> ManifestDiff:
    """Compare discovered sitemap entries against the saved ingestion_manifest.

    Updates the manifest with newly discovered or changed entries and optionally marks
    missing active URLs as removed.
    """
    now = utc_now()
    incoming_map = {e.url: e for e in entries}

    new_urls: list[SitemapEntry] = []
    changed_urls: list[SitemapEntry] = []
    unchanged_urls: list[SitemapEntry] = []
    removed_urls: list[str] = []

    with db.session() as conn:
        existing_rows = conn.execute(
            "SELECT url, lastmod, status FROM ingestion_manifest"
        ).fetchall()
        existing = {row["url"]: dict(row) for row in existing_rows}

        for url, entry in incoming_map.items():
            prev = existing.get(url)
            if prev is None:
                new_urls.append(entry)
                conn.execute(
                    """
                    INSERT INTO ingestion_manifest(url, lastmod, status, attempts, discovered_at, updated_at)
                    VALUES (?, ?, 'pending', 0, ?, ?)
                    """,
                    (url, entry.lastmod, now, now),
                )
            elif prev["status"] == "removed":
                changed_urls.append(entry)
                conn.execute(
                    """
                    UPDATE ingestion_manifest
                    SET lastmod = ?, status = 'pending', attempts = 0, last_error = '', updated_at = ?
                    WHERE url = ?
                    """,
                    (entry.lastmod, now, url),
                )
            elif entry.lastmod and prev["lastmod"] and entry.lastmod != prev["lastmod"]:
                changed_urls.append(entry)
                conn.execute(
                    """
                    UPDATE ingestion_manifest
                    SET lastmod = ?, status = 'pending', updated_at = ?
                    WHERE url = ?
                    """,
                    (entry.lastmod, now, url),
                )
            elif prev["status"] in ("pending", "failed"):
                # Resume unfinished or previously failed pages
                changed_urls.append(entry)
            else:
                unchanged_urls.append(entry)

        if mark_removed:
            for url, prev in existing.items():
                if url not in incoming_map and prev["status"] != "removed":
                    removed_urls.append(url)
                    conn.execute(
                        "UPDATE ingestion_manifest SET status = 'removed', updated_at = ? WHERE url = ?",
                        (now, url),
                    )
                    conn.execute(
                        "UPDATE articles SET is_active = 0, updated_at = ? WHERE url = ?",
                        (now, url),
                    )
                    article_row = conn.execute(
                        "SELECT article_id FROM articles WHERE url = ?", (url,)
                    ).fetchone()
                    if article_row:
                        aid = article_row["article_id"]
                        conn.execute(
                            "UPDATE chunks SET is_active = 0 WHERE article_id = ?", (aid,)
                        )
                        conn.execute(
                            "DELETE FROM chunks_fts WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE article_id = ?)",
                            (aid,),
                        )
                        conn.execute(
                            "UPDATE images SET is_active = 0, updated_at = ? WHERE article_id = ?",
                            (now, aid),
                        )

    return ManifestDiff(
        new_urls=new_urls,
        changed_urls=changed_urls,
        unchanged_urls=unchanged_urls,
        removed_urls=removed_urls,
    )
