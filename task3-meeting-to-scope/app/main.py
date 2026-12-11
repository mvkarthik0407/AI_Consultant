"""FastAPI server for Task 3: Meeting to Scope of Work."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

TASK3_ROOT = Path(__file__).resolve().parents[1]
if str(TASK3_ROOT) not in sys.path:
    sys.path.insert(0, str(TASK3_ROOT))

from agents.estimation_agent import estimate_effort
from agents.feasibility_agent import check_requirements_feasibility
from agents.proposal_agent import draft_proposal
from agents.scope_agent import build_scope_of_work
from agents.transcript_analyst import analyze_transcript
from app.config import settings
from app.db import ScopeDatabase, utc_now
from app.knowledge_client import KnowledgeBrainClient
from app.models import (
    ApproveVersionRequest,
    EstimationSummary,
    FollowupTranscriptRequest,
    ProcessTranscriptRequest,
    StructuredRequirement,
)
from scope_diff.comparator import finalize_change_report, merge_and_diff_against_baseline


def _log_audit(db: ScopeDatabase, project_id: str, action: str, actor: str, details: dict) -> None:
    with db.session() as conn:
        conn.execute(
            "INSERT INTO audit_logs(log_id, project_id, action, actor, details_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("log_" + uuid.uuid4().hex[:12], project_id, action, actor, json.dumps(details), utc_now()),
        )


def create_app(db_path: str | None = None, kb_url: str | None = None) -> FastAPI:
    db = ScopeDatabase(db_path)
    kb_client = KnowledgeBrainClient(base_url=kb_url)

    app = FastAPI(
        title="AI Tech Consultant — Meeting to Scope API (Task 3)",
        description="Multi-agent transcript analysis, Task 1 feasibility checks, estimation, scope diffing, and human approval.",
        version="1.0.0",
    )
    app.state.db = db
    app.state.kb_client = kb_client

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict:
        kb_h = await kb_client.check_health()
        with db.session() as conn:
            proj_count = conn.execute("SELECT COUNT(*) AS n FROM projects").fetchone()["n"]
            ver_count = conn.execute("SELECT COUNT(*) AS n FROM scope_versions").fetchone()["n"]
        return {
            "status": "ok",
            "service": "task3-meeting-to-scope",
            "llm_mode": settings.active_provider,
            "knowledge_brain_connected": kb_h.get("ok", False),
            "total_projects": proj_count,
            "total_scope_versions": ver_count,
        }

    @app.get("/transcripts/samples")
    def list_sample_transcripts() -> dict:
        t_dir = TASK3_ROOT / "transcripts"
        samples = []
        for fname in sorted(t_dir.glob("*.txt")):
            samples.append(
                {
                    "filename": fname.name,
                    "content": fname.read_text(encoding="utf-8"),
                }
            )
        return {"samples": samples}

    @app.get("/projects")
    def list_projects() -> dict:
        with db.session() as conn:
            rows = conn.execute(
                """
                SELECT p.*,
                  (SELECT COUNT(*) FROM scope_versions v WHERE v.project_id = p.project_id) AS version_count,
                  (SELECT status FROM scope_versions v WHERE v.project_id = p.project_id ORDER BY version DESC LIMIT 1) AS latest_status,
                  (SELECT version FROM scope_versions v WHERE v.project_id = p.project_id ORDER BY version DESC LIMIT 1) AS latest_version
                FROM projects p
                ORDER BY p.updated_at DESC
                """
            ).fetchall()
        return {"projects": [dict(r) for r in rows]}

    @app.get("/projects/{project_id}")
    def get_project(project_id: str) -> dict:
        with db.session() as conn:
            proj = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
            if not proj:
                raise HTTPException(status_code=404, detail="Project not found")
            versions = conn.execute(
                "SELECT * FROM scope_versions WHERE project_id = ? ORDER BY version DESC",
                (project_id,),
            ).fetchall()
            transcripts = conn.execute(
                "SELECT transcript_id, meeting_title, meeting_date, is_followup, chunk_count, created_at FROM transcripts WHERE project_id = ? ORDER BY created_at ASC",
                (project_id,),
            ).fetchall()
            audits = conn.execute(
                "SELECT * FROM audit_logs WHERE project_id = ? ORDER BY created_at DESC LIMIT 50",
                (project_id,),
            ).fetchall()

        parsed_versions = []
        for v in versions:
            vd = dict(v)
            vd["requirements"] = json.loads(vd.pop("requirements_json"))
            vd["feasibility"] = json.loads(vd.pop("feasibility_json"))
            vd["scope"] = json.loads(vd.pop("scope_json"))
            vd["estimates"] = json.loads(vd.pop("estimates_json"))
            vd["open_questions"] = json.loads(vd.pop("open_questions_json"))
            cr = vd.pop("change_report_json")
            vd["change_report"] = json.loads(cr) if cr else None
            parsed_versions.append(vd)

        return {
            "project": dict(proj),
            "versions": parsed_versions,
            "transcripts": [dict(t) for t in transcripts],
            "audit_logs": [dict(a) for a in audits],
        }

    @app.post("/projects/process")
    async def process_initial_transcript(req: ProcessTranscriptRequest) -> dict:
        project_id = "prj_" + uuid.uuid4().hex[:10]
        transcript_id = "trn_" + uuid.uuid4().hex[:10]
        version_id = "ver_" + uuid.uuid4().hex[:10]
        now = utc_now()

        # Agent 1: Staged transcript analysis
        analysis = await analyze_transcript(req.transcript_text, model=req.model)
        deadline = req.target_deadline or analysis.target_deadline

        # Agent 2: Product feasibility via Task 1 Knowledge Brain API
        findings, reqs_with_feas, feas_lat, feas_cost = await check_requirements_feasibility(
            analysis.requirements, kb_client, model=req.model
        )

        # Agent 3: Scope of work
        scope, scope_lat, scope_cost = await build_scope_of_work(
            project_name=req.project_name,
            client_name=req.client_name,
            requirements=reqs_with_feas,
            findings=findings,
            open_questions=analysis.open_questions,
            target_deadline=deadline,
            model=req.model,
        )

        # Agent 4: Effort estimation
        estimates, final_reqs, est_lat, est_cost = await estimate_effort(
            scope=scope,
            findings=findings,
            hourly_rate=req.hourly_rate,
            model=req.model,
        )
        scope = scope.model_copy(update={"agreed_requirements": final_reqs})

        # Agent 5: Proposal generation
        proposal_md, prop_lat, prop_cost = await draft_proposal(
            project_name=req.project_name,
            client_name=req.client_name,
            version=1,
            scope=scope,
            estimates=estimates,
            findings=findings,
            target_deadline=deadline,
            model=req.model,
        )

        total_lat = round(analysis.latency_ms + feas_lat + scope_lat + est_lat + prop_lat, 2)
        total_cost = round(analysis.cost_usd + feas_cost + scope_cost + est_cost + prop_cost, 6)

        with db.session() as conn:
            conn.execute(
                """
                INSERT INTO projects(project_id, project_name, client_name, target_deadline, approved_baseline_version, created_at, updated_at)
                VALUES (?, ?, ?, ?, NULL, ?, ?)
                """,
                (project_id, req.project_name, req.client_name, deadline, now, now),
            )
            conn.execute(
                """
                INSERT INTO transcripts(transcript_id, project_id, meeting_title, meeting_date, is_followup, transcript_text, chunk_count, created_at)
                VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (transcript_id, project_id, req.meeting_title, req.meeting_date, req.transcript_text, analysis.chunk_count, now),
            )
            conn.execute(
                """
                INSERT INTO scope_versions(
                    version_id, project_id, version, transcript_id, status,
                    requirements_json, feasibility_json, scope_json, estimates_json,
                    proposal_markdown, change_report_json, open_questions_json,
                    model, latency_ms, cost_usd, created_at
                )
                VALUES (?, ?, 1, ?, 'pending_approval', ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    version_id,
                    project_id,
                    transcript_id,
                    json.dumps([r.model_dump() for r in final_reqs]),
                    json.dumps([f.model_dump() for f in findings]),
                    json.dumps(scope.model_dump()),
                    json.dumps(estimates.model_dump()),
                    proposal_md,
                    json.dumps(analysis.open_questions),
                    analysis.model,
                    total_lat,
                    total_cost,
                    now,
                ),
            )

        _log_audit(
            db,
            project_id,
            "processed_initial_transcript",
            "ai_agent_team",
            {"version": 1, "requirements": len(final_reqs), "chunks": analysis.chunk_count},
        )
        return get_project(project_id)

    @app.post("/projects/{project_id}/approve")
    def approve_version(project_id: str, req: ApproveVersionRequest) -> dict:
        now = utc_now()
        with db.session() as conn:
            proj = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
            if not proj:
                raise HTTPException(status_code=404, detail="Project not found")

            if req.version is not None:
                ver_row = conn.execute(
                    "SELECT * FROM scope_versions WHERE project_id = ? AND version = ?",
                    (project_id, req.version),
                ).fetchone()
            else:
                ver_row = conn.execute(
                    "SELECT * FROM scope_versions WHERE project_id = ? ORDER BY version DESC LIMIT 1",
                    (project_id,),
                ).fetchone()

            if not ver_row:
                raise HTTPException(status_code=404, detail="Scope version not found")

            target_ver = int(ver_row["version"])
            conn.execute(
                """
                UPDATE scope_versions
                SET status = 'approved', approved_at = ?, approved_by = ?, approval_notes = ?
                WHERE version_id = ?
                """,
                (now, req.reviewer_name, req.notes, ver_row["version_id"]),
            )
            conn.execute(
                "UPDATE projects SET approved_baseline_version = ?, updated_at = ? WHERE project_id = ?",
                (target_ver, now, project_id),
            )

        _log_audit(
            db,
            project_id,
            "approved_scope_baseline",
            req.reviewer_name,
            {"approved_version": target_ver, "notes": req.notes},
        )
        return get_project(project_id)

    @app.post("/projects/{project_id}/followup")
    async def process_followup_transcript(project_id: str, req: FollowupTranscriptRequest) -> dict:
        with db.session() as conn:
            proj = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
            if not proj:
                raise HTTPException(status_code=404, detail="Project not found")
            baseline_ver = proj["approved_baseline_version"]
            if baseline_ver is None:
                raise HTTPException(
                    status_code=409,
                    detail="Cannot run follow-up diff before an initial baseline version is human-approved.",
                )
            base_row = conn.execute(
                "SELECT * FROM scope_versions WHERE project_id = ? AND version = ?",
                (project_id, baseline_ver),
            ).fetchone()
            latest_row = conn.execute(
                "SELECT MAX(version) AS max_v FROM scope_versions WHERE project_id = ?",
                (project_id,),
            ).fetchone()

        baseline_reqs = [StructuredRequirement(**r) for r in json.loads(base_row["requirements_json"])]
        baseline_est = EstimationSummary(**json.loads(base_row["estimates_json"]))
        new_version = int(latest_row["max_v"]) + 1

        # Agent 1: Extract follow-up changes
        followup_analysis = await analyze_transcript(req.transcript_text, model=req.model)
        new_deadline = req.target_deadline or followup_analysis.target_deadline or proj["target_deadline"]

        # Compare strictly against APPROVED baseline
        merged_reqs, change_items, base_hours = merge_and_diff_against_baseline(
            baseline_version=int(baseline_ver),
            new_version=new_version,
            baseline_reqs=baseline_reqs,
            baseline_estimates=baseline_est,
            baseline_deadline=proj["target_deadline"],
            followup_reqs=followup_analysis.requirements,
            followup_deadline=new_deadline,
        )

        # Agent 2: Feasibility check for updated/new requirements via Task 1 API
        findings, reqs_with_feas, feas_lat, feas_cost = await check_requirements_feasibility(
            merged_reqs, kb_client, model=req.model
        )

        # Agent 3: Revised Scope
        base_questions = json.loads(base_row["open_questions_json"])
        combined_questions = list(dict.fromkeys(base_questions + followup_analysis.open_questions))
        scope, scope_lat, scope_cost = await build_scope_of_work(
            project_name=proj["project_name"],
            client_name=proj["client_name"],
            requirements=reqs_with_feas,
            findings=findings,
            open_questions=combined_questions,
            target_deadline=new_deadline,
            model=req.model,
        )

        # Agent 4: Re-estimate
        estimates, final_reqs, est_lat, est_cost = await estimate_effort(
            scope=scope,
            findings=findings,
            hourly_rate=baseline_est.hourly_rate,
            model=req.model,
        )
        scope = scope.model_copy(update={"agreed_requirements": final_reqs})

        # Finalize diff report
        change_report = finalize_change_report(
            baseline_version=int(baseline_ver),
            new_version=new_version,
            changes=change_items,
            baseline_hours=base_hours,
            new_estimates=estimates,
        )

        # Agent 5: Revised Proposal
        proposal_md, prop_lat, prop_cost = await draft_proposal(
            project_name=proj["project_name"],
            client_name=proj["client_name"],
            version=new_version,
            scope=scope,
            estimates=estimates,
            findings=findings,
            target_deadline=new_deadline,
            change_report=change_report,
            model=req.model,
        )

        now = utc_now()
        transcript_id = "trn_" + uuid.uuid4().hex[:10]
        version_id = "ver_" + uuid.uuid4().hex[:10]
        total_lat = round(followup_analysis.latency_ms + feas_lat + scope_lat + est_lat + prop_lat, 2)
        total_cost = round(followup_analysis.cost_usd + feas_cost + scope_cost + est_cost + prop_cost, 6)

        with db.session() as conn:
            conn.execute(
                """
                INSERT INTO transcripts(transcript_id, project_id, meeting_title, meeting_date, is_followup, transcript_text, chunk_count, created_at)
                VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (transcript_id, project_id, req.meeting_title, req.meeting_date, req.transcript_text, followup_analysis.chunk_count, now),
            )
            conn.execute(
                """
                INSERT INTO scope_versions(
                    version_id, project_id, version, transcript_id, status,
                    requirements_json, feasibility_json, scope_json, estimates_json,
                    proposal_markdown, change_report_json, open_questions_json,
                    model, latency_ms, cost_usd, created_at
                )
                VALUES (?, ?, ?, ?, 'pending_approval', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    version_id,
                    project_id,
                    new_version,
                    transcript_id,
                    json.dumps([r.model_dump() for r in final_reqs]),
                    json.dumps([f.model_dump() for f in findings]),
                    json.dumps(scope.model_dump()),
                    json.dumps(estimates.model_dump()),
                    proposal_md,
                    json.dumps(change_report.model_dump()),
                    json.dumps(combined_questions),
                    followup_analysis.model,
                    total_lat,
                    total_cost,
                    now,
                ),
            )
            conn.execute(
                "UPDATE projects SET target_deadline = ?, updated_at = ? WHERE project_id = ?",
                (new_deadline, now, project_id),
            )

        _log_audit(
            db,
            project_id,
            "processed_followup_diff",
            "ai_agent_team",
            {
                "baseline_version": baseline_ver,
                "new_version": new_version,
                "changes_detected": len(change_items),
            },
        )
        return get_project(project_id)

    @app.get("/projects/{project_id}/export")
    def export_approved_proposal(project_id: str, version: int | None = None) -> dict:
        with db.session() as conn:
            if version is not None:
                row = conn.execute(
                    "SELECT * FROM scope_versions WHERE project_id = ? AND version = ?",
                    (project_id, version),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM scope_versions WHERE project_id = ? ORDER BY version DESC LIMIT 1",
                    (project_id,),
                ).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Proposal version not found")
        if row["status"] != "approved":
            raise HTTPException(
                status_code=409,
                detail=f"Version {row['version']} is '{row['status']}'. Human approval is required before sending to the client.",
            )
        return {
            "project_id": project_id,
            "version": row["version"],
            "approved_by": row["approved_by"],
            "approved_at": row["approved_at"],
            "proposal_markdown": row["proposal_markdown"],
        }

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.meeting_scope_host,
        port=settings.meeting_scope_port,
        reload=False,
    )
