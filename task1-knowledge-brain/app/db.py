"""SQLite database management and schema for Task 1: Knowledge Brain."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .config import settings


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS ingestion_manifest (
    url TEXT PRIMARY KEY,
    lastmod TEXT DEFAULT '',
    etag TEXT DEFAULT '',
    content_hash TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending', -- pending | completed | failed | removed
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT DEFAULT '',
    discovered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS articles (
    article_id TEXT PRIMARY KEY,
    url TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    sections_json TEXT NOT NULL,
    last_modified TEXT DEFAULT '',
    content_hash TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    ingested_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS article_revisions (
    revision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    title TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    sections_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    FOREIGN KEY(article_id) REFERENCES articles(article_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS images (
    image_id TEXT PRIMARY KEY,
    article_id TEXT NOT NULL,
    article_url TEXT NOT NULL,
    image_url TEXT NOT NULL,
    local_path TEXT DEFAULT '',
    alt_text TEXT DEFAULT '',
    section_heading TEXT DEFAULT '',
    surrounding_text TEXT DEFAULT '',
    position_index INTEGER NOT NULL DEFAULT 0,
    vision_description TEXT DEFAULT '',
    uncertain INTEGER NOT NULL DEFAULT 0,
    image_hash TEXT DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(article_id) REFERENCES articles(article_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    article_id TEXT NOT NULL,
    article_title TEXT NOT NULL,
    url TEXT NOT NULL,
    section_heading TEXT DEFAULT '',
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    chunk_type TEXT NOT NULL DEFAULT 'text', -- text | image_context | expert_knowledge
    image_ids_json TEXT NOT NULL DEFAULT '[]',
    embedding_json TEXT DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    article_title,
    section_heading,
    content,
    tokenize = 'porter unicode61'
);

CREATE TABLE IF NOT EXISTS escalations (
    escalation_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    reason TEXT NOT NULL,
    evidence_summary TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open', -- open | resolved | dismissed
    caller TEXT DEFAULT 'api',
    created_at TEXT NOT NULL,
    resolved_at TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS expert_knowledge (
    knowledge_id TEXT PRIMARY KEY,
    escalation_id TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    expert_name TEXT NOT NULL,
    supporting_url TEXT DEFAULT '',
    scope TEXT NOT NULL DEFAULT 'global', -- global | customer_specific
    version INTEGER NOT NULL DEFAULT 1,
    approved_for_retrieval INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(escalation_id) REFERENCES escalations(escalation_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS daily_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running', -- running | completed | failed
    pages_added INTEGER NOT NULL DEFAULT 0,
    pages_updated INTEGER NOT NULL DEFAULT 0,
    pages_unchanged INTEGER NOT NULL DEFAULT 0,
    pages_removed INTEGER NOT NULL DEFAULT 0,
    pages_failed INTEGER NOT NULL DEFAULT 0,
    duration_ms REAL NOT NULL DEFAULT 0.0,
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS query_logs (
    request_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    status TEXT NOT NULL,
    needs_human INTEGER NOT NULL,
    confidence REAL DEFAULT NULL,
    retrieval_mode TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    caller TEXT DEFAULT 'api',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path or settings.kb_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.session() as conn:
            conn.executescript(SCHEMA_SQL)

    def set_state(self, key: str, value: dict | str) -> None:
        payload = value if isinstance(value, str) else json.dumps(value)
        with self.session() as conn:
            conn.execute(
                """
                INSERT INTO system_state(key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, payload, utc_now()),
            )

    def get_state(self, key: str) -> str | None:
        with self.session() as conn:
            row = conn.execute("SELECT value FROM system_state WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else None
