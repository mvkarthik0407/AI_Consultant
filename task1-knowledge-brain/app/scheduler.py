"""Daily incremental ingestion scheduler and rollback utilities."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from app.config import settings
from app.db import Database, utc_now
from app.llm import ClaudeClient
from ingestion.crawler import IngestionSummary, run_ingestion_job
from retrieval.embeddings import EmbeddingEngine


async def daily_sync_loop(
    db: Database,
    embedder: EmbeddingEngine,
    llm_client: ClaudeClient,
    stop_event: asyncio.Event,
) -> None:
    """Background loop checking once per hour if daily sync is due at configured UTC hour."""
    last_run_date: str | None = None
    while not stop_event.is_set():
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        if (
            settings.kb_daily_sync_enabled
            and now.hour == settings.kb_daily_sync_hour
            and last_run_date != today
        ):
            last_run_date = today
            try:
                await run_ingestion_job(db, embedder, llm_client)
            except Exception:
                pass
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=3600.0)
        except asyncio.TimeoutError:
            continue


async def trigger_daily_sync_once(
    db: Database,
    embedder: EmbeddingEngine,
    llm_client: ClaudeClient,
    *,
    sitemap_url: str | None = None,
    max_pages: int | None = None,
) -> IngestionSummary:
    return await run_ingestion_job(
        db,
        embedder,
        llm_client,
        sitemap_url=sitemap_url,
        max_pages=max_pages,
        force_reprocess=False,
    )


def rollback_article_version(db: Database, article_id: str, target_version: int) -> bool:
    """Restore an article's previous revision if an ingestion run corrupted content."""
    with db.session() as conn:
        rev = conn.execute(
            "SELECT * FROM article_revisions WHERE article_id = ? AND version = ?",
            (article_id, target_version),
        ).fetchone()
        if not rev:
            return False
        conn.execute(
            """
            UPDATE articles
            SET title = ?, raw_text = ?, sections_json = ?, content_hash = ?,
                version = ?, is_active = 1, updated_at = ?
            WHERE article_id = ?
            """,
            (
                rev["title"],
                rev["raw_text"],
                rev["sections_json"],
                rev["content_hash"],
                rev["version"],
                utc_now(),
                article_id,
            ),
        )
        return True
