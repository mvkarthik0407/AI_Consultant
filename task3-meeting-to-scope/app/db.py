"""SQLite persistence for Task 3: Projects, transcripts, versioned scopes, approvals, audit logs."""

from __future__ import annotations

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

CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    project_name TEXT NOT NULL,
    client_name TEXT NOT NULL,
    target_deadline TEXT DEFAULT NULL,
    approved_baseline_version INTEGER DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transcripts (
    transcript_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    meeting_title TEXT NOT NULL,
    meeting_date TEXT NOT NULL,
    is_followup INTEGER NOT NULL DEFAULT 0,
    transcript_text TEXT NOT NULL,
    chunk_count INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS scope_versions (
    version_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    transcript_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_approval', -- pending_approval | approved | superseded
    requirements_json TEXT NOT NULL,
    feasibility_json TEXT NOT NULL,
    scope_json TEXT NOT NULL,
    estimates_json TEXT NOT NULL,
    proposal_markdown TEXT NOT NULL,
    change_report_json TEXT DEFAULT NULL,
    open_questions_json TEXT NOT NULL DEFAULT '[]',
    model TEXT NOT NULL,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL,
    approved_at TEXT DEFAULT NULL,
    approved_by TEXT DEFAULT NULL,
    approval_notes TEXT DEFAULT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_logs (
    log_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class ScopeDatabase:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path or settings.scope_db_path)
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
