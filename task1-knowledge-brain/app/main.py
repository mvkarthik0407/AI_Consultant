"""FastAPI server for Task 1: Knowledge Brain."""

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

TASK1_ROOT = Path(__file__).resolve().parents[1]
if str(TASK1_ROOT) not in sys.path:
    sys.path.insert(0, str(TASK1_ROOT))

from app.config import settings
from app.db import Database
from app.llm import ClaudeClient
from app.models import (
    EscalationCreateRequest,
    EscalationRecord,
    EscalationResolveRequest,
    HealthResponse,
    IngestionRunRequest,
    IngestionStatusResponse,
    QueryRequest,
    QueryResponse,
)
from app.scheduler import daily_sync_loop, rollback_article_version
from app.seed_sample_kb import seed_sample_corpus
from ingestion.crawler import run_ingestion_job
from rag.pipeline import answer_question, create_escalation, resolve_escalation
from retrieval.embeddings import EmbeddingEngine


class AppState:
    def __init__(self, db_path: str | None = None) -> None:
        self.db = Database(db_path)
        self.embedder = EmbeddingEngine()
        self.llm = ClaudeClient()
        self.job_running = False
        self.current_job_id: str | None = None
        self.stop_event = asyncio.Event()


def create_app(db_path: str | None = None) -> FastAPI:
    state = AppState(db_path=db_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(
            daily_sync_loop(state.db, state.embedder, state.llm, state.stop_event)
        )
        try:
            yield
        finally:
            state.stop_event.set()
            task.cancel()

    app = FastAPI(
        title="AI Tech Consultant — Knowledge Brain API (Task 1)",
        description="Shared RAG, multimodal screenshot understanding, daily sitemap sync, and escalation service.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.kb = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        with state.db.session() as conn:
            active_articles = conn.execute(
                "SELECT COUNT(*) AS n FROM articles WHERE is_active = 1"
            ).fetchone()["n"]
            total_chunks = conn.execute(
                "SELECT COUNT(*) AS n FROM chunks WHERE is_active = 1"
            ).fetchone()["n"]
            total_images = conn.execute(
                "SELECT COUNT(*) AS n FROM images WHERE is_active = 1"
            ).fetchone()["n"]
            open_escalations = conn.execute(
                "SELECT COUNT(*) AS n FROM escalations WHERE status = 'open'"
            ).fetchone()["n"]

        return HealthResponse(
            status="ok",
            llm_mode=state.llm.active_provider,
            active_articles=active_articles,
            total_chunks=total_chunks,
            total_images=total_images,
            open_escalations=open_escalations,
            embedding_backend=state.embedder.backend_name,
        )

    @app.post("/query", response_model=QueryResponse)
    async def query_knowledge(req: QueryRequest) -> QueryResponse:
        return await answer_question(state.db, state.embedder, state.llm, req)

    async def _run_job_bg(req: IngestionRunRequest) -> None:
        state.job_running = True
        try:
            summary = await run_ingestion_job(
                state.db,
                state.embedder,
                state.llm,
                sitemap_url=req.sitemap_url,
                seed_urls=req.seed_urls,
                max_pages=req.max_pages,
                force_reprocess=req.force_reprocess,
                process_images=req.process_images,
                chunk_strategy=req.chunk_strategy,
            )
            state.current_job_id = summary.run_id
        finally:
            state.job_running = False

    @app.post("/ingestion/run")
    async def start_ingestion(
        req: IngestionRunRequest,
        background_tasks: BackgroundTasks,
        wait: bool = False,
    ) -> dict:
        if state.job_running:
            raise HTTPException(status_code=409, detail="An ingestion job is already running.")
        if wait:
            state.job_running = True
            try:
                summary = await run_ingestion_job(
                    state.db,
                    state.embedder,
                    state.llm,
                    sitemap_url=req.sitemap_url,
                    seed_urls=req.seed_urls,
                    max_pages=req.max_pages,
                    force_reprocess=req.force_reprocess,
                    process_images=req.process_images,
                    chunk_strategy=req.chunk_strategy,
                )
                return {
                    "status": "completed",
                    "run_id": summary.run_id,
                    "pages_added": summary.pages_added,
                    "pages_updated": summary.pages_updated,
                    "pages_unchanged": summary.pages_unchanged,
                    "pages_removed": summary.pages_removed,
                    "pages_failed": summary.pages_failed,
                    "duration_ms": summary.duration_ms,
                }
            finally:
                state.job_running = False

        background_tasks.add_task(_run_job_bg, req)
        return {"status": "started", "message": "Ingestion job queued in background."}

    @app.get("/ingestion/status", response_model=IngestionStatusResponse)
    def ingestion_status() -> IngestionStatusResponse:
        with state.db.session() as conn:
            counts = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                    SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                    SUM(CASE WHEN status = 'removed' THEN 1 ELSE 0 END) AS removed
                FROM ingestion_manifest
                """
            ).fetchone()
            active_articles = conn.execute(
                "SELECT COUNT(*) AS n FROM articles WHERE is_active = 1"
            ).fetchone()["n"]
            total_chunks = conn.execute(
                "SELECT COUNT(*) AS n FROM chunks WHERE is_active = 1"
            ).fetchone()["n"]
            total_images = conn.execute(
                "SELECT COUNT(*) AS n FROM images WHERE is_active = 1"
            ).fetchone()["n"]
            last_run_row = conn.execute(
                "SELECT * FROM daily_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()

        return IngestionStatusResponse(
            job_running=state.job_running,
            current_job_id=state.current_job_id,
            total_manifest_urls=counts["total"] or 0,
            completed_urls=counts["completed"] or 0,
            pending_urls=counts["pending"] or 0,
            failed_urls=counts["failed"] or 0,
            removed_urls=counts["removed"] or 0,
            active_articles=active_articles,
            total_chunks=total_chunks,
            total_images=total_images,
            last_run=dict(last_run_row) if last_run_row else None,
        )

    @app.get("/articles")
    def list_articles(include_inactive: bool = False, limit: int = 100) -> dict:
        with state.db.session() as conn:
            where = "" if include_inactive else "WHERE is_active = 1"
            rows = conn.execute(
                f"""
                SELECT article_id, url, title, last_modified, version, is_active, updated_at
                FROM articles {where}
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return {"articles": [dict(r) for r in rows]}

    @app.get("/articles/{article_id}")
    def get_article(article_id: str) -> dict:
        with state.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM articles WHERE article_id = ?", (article_id,)
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Article not found")
            images = conn.execute(
                "SELECT * FROM images WHERE article_id = ? AND is_active = 1",
                (article_id,),
            ).fetchall()
            chunks = conn.execute(
                "SELECT chunk_id, section_heading, chunk_type, content FROM chunks WHERE article_id = ? AND is_active = 1 ORDER BY chunk_index",
                (article_id,),
            ).fetchall()
        data = dict(row)
        data["sections"] = json.loads(data.pop("sections_json", "[]"))
        data["images"] = [dict(i) for i in images]
        data["chunks"] = [dict(c) for c in chunks]
        return data

    @app.post("/articles/{article_id}/rollback/{version}")
    def rollback_article(article_id: str, version: int) -> dict:
        ok = rollback_article_version(state.db, article_id, version)
        if not ok:
            raise HTTPException(status_code=404, detail="Article revision not found")
        return {"status": "rolled_back", "article_id": article_id, "version": version}

    @app.post("/escalations", response_model=EscalationRecord)
    def create_escalation_endpoint(req: EscalationCreateRequest) -> EscalationRecord:
        esc_id = create_escalation(
            state.db,
            question=req.question,
            reason=req.reason,
            evidence_summary=req.evidence_summary,
            caller=req.caller,
        )
        with state.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM escalations WHERE escalation_id = ?", (esc_id,)
            ).fetchone()
        return EscalationRecord(**dict(row))

    @app.get("/escalations")
    def list_escalations(status: str | None = None) -> dict:
        with state.db.session() as conn:
            if status:
                rows = conn.execute(
                    """
                    SELECT e.*, k.expert_name, k.answer AS expert_answer, k.supporting_url, k.scope
                    FROM escalations e
                    LEFT JOIN expert_knowledge k ON e.escalation_id = k.escalation_id
                    WHERE e.status = ?
                    ORDER BY e.created_at DESC
                    """,
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT e.*, k.expert_name, k.answer AS expert_answer, k.supporting_url, k.scope
                    FROM escalations e
                    LEFT JOIN expert_knowledge k ON e.escalation_id = k.escalation_id
                    ORDER BY e.created_at DESC
                    """
                ).fetchall()
        return {"escalations": [dict(r) for r in rows]}

    @app.post("/escalations/{escalation_id}/resolve", response_model=EscalationRecord)
    def resolve_escalation_endpoint(
        escalation_id: str, req: EscalationResolveRequest
    ) -> EscalationRecord:
        try:
            return resolve_escalation(
                state.db,
                state.embedder,
                escalation_id=escalation_id,
                expert_name=req.expert_name,
                answer=req.answer,
                supporting_url=req.supporting_url,
                scope=req.scope,
                approved_for_retrieval=req.approved_for_retrieval,
                expires_at=req.expires_at,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Escalation not found")

    @app.get("/daily-runs")
    def list_daily_runs(limit: int = 20) -> dict:
        with state.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM daily_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return {"runs": [dict(r) for r in rows]}

    @app.post("/demo/seed")
    def seed_demo_data(force: bool = False) -> dict:
        result = seed_sample_corpus(state.db, state.embedder, force=force)
        return {"status": "seeded", **result}

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.knowledge_brain_host,
        port=settings.knowledge_brain_port,
        reload=False,
    )
