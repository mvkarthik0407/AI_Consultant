"""Comprehensive tests for Task 3: Meeting to Scope of Work."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

TASK3_ROOT = Path(__file__).resolve().parents[1]
if str(TASK3_ROOT) not in sys.path:
    sys.path.insert(0, str(TASK3_ROOT))

from agents.transcript_analyst import chunk_transcript
from app.config import settings
from app.main import create_app

# Keep unit tests deterministic and offline even when .env has a live API key
settings.llm_mode = "mock"


def _start_mock_kb_server(mode: str = "ok"):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/health":
                self.send_response(200 if mode == "ok" else 503)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "ok" if mode == "ok" else "degraded"}).encode())
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("content-length", 0))
            body = json.loads(self.rfile.read(length).decode() or "{}")
            q = body.get("question", "").lower()

            if mode == "down":
                self.send_response(503)
                self.end_headers()
                return

            if "sap" in q or "blockchain" in q:
                payload = {
                    "status": "insufficient_evidence",
                    "answer": "No documented capability found.",
                    "sources": [],
                    "needs_human": True,
                    "escalation_id": "esc_301",
                }
            elif any(k in q for k in ("ai natural-language", "semantic search", "map-split", "price-range", "multi-item", "ups", "erp")):
                payload = {
                    "status": "answered",
                    "answer": "Not supported natively; requires custom integration or custom widget development.",
                    "sources": [{"title": "Limitations", "url": "https://support.brilliantdirectories.com/limits", "relevance": 0.9}],
                    "needs_human": False,
                }
            elif "radius" in q:
                payload = {
                    "status": "answered",
                    "answer": "Supported via built-in settings with limitation: requires a valid Google Maps Places API Key.",
                    "sources": [{"title": "Member Search", "url": "https://support.brilliantdirectories.com/search", "relevance": 0.9}],
                    "needs_human": False,
                }
            else:
                payload = {
                    "status": "answered",
                    "answer": "Supported natively via Admin Dashboard settings.",
                    "sources": [{"title": "Settings Guide", "url": "https://support.brilliantdirectories.com/settings", "relevance": 0.9}],
                    "needs_human": False,
                }

            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return f"http://127.0.0.1:{port}", server


def test_long_transcript_chunking_preserves_overlap() -> None:
    lines = [f"[00:0{i//10}:{i%10}0] Sarah (Client): Requirement statement number {i} with enough words to exceed chunk limits." for i in range(40)]
    chunks = chunk_transcript("\n".join(lines), max_chars=700, overlap_lines=2)
    assert len(chunks) >= 4
    # Last line of chunk 0 should appear in chunk 1 due to overlap
    last_line_c0 = chunks[0].splitlines()[-1]
    assert last_line_c0 in chunks[1]


def test_full_workflow_approval_gate_and_followup_diff(tmp_path: Path) -> None:
    kb_url, kb_srv = _start_mock_kb_server("ok")
    try:
        app = create_app(db_path=str(tmp_path / "scope.db"), kb_url=kb_url)
        t_dir = TASK3_ROOT / "transcripts"
        meeting_a = (t_dir / "meeting_a_website.txt").read_text(encoding="utf-8")
        meeting_c = (t_dir / "meeting_c_followup.txt").read_text(encoding="utf-8")

        with TestClient(app) as client:
            # 1. Process Meeting A
            r1 = client.post(
                "/projects/process",
                json={
                    "project_name": "GreenLeaf Organic Directory",
                    "client_name": "GreenLeaf Organic",
                    "meeting_title": "Discovery Meeting A",
                    "meeting_date": "2026-10-20",
                    "transcript_text": meeting_a,
                    "target_deadline": "2026-12-15",
                },
            )
            assert r1.status_code == 200
            proj = r1.json()
            pid = proj["project"]["project_id"]
            v1 = proj["versions"][0]
            assert v1["version"] == 1
            assert v1["status"] == "pending_approval"
            assert any(f["classification"] == "existing_configuration" for f in v1["feasibility"])
            assert any(f["classification"] == "potential_custom_development" for f in v1["feasibility"])

            # 2. Export blocked until human approval
            exp_blocked = client.get(f"/projects/{pid}/export")
            assert exp_blocked.status_code == 409

            # 3. Follow-up blocked until baseline is approved
            fu_blocked = client.post(
                f"/projects/{pid}/followup",
                json={"transcript_text": meeting_c},
            )
            assert fu_blocked.status_code == 409

            # 4. Human approves v1 baseline
            app_res = client.post(
                f"/projects/{pid}/approve",
                json={"version": 1, "reviewer_name": "Principal Consultant", "notes": "Baseline approved"},
            )
            assert app_res.status_code == 200
            assert app_res.json()["project"]["approved_baseline_version"] == 1

            exp_ok = client.get(f"/projects/{pid}/export")
            assert exp_ok.status_code == 200
            assert "GreenLeaf Organic Directory" in exp_ok.json()["proposal_markdown"]

            # 5. Process Meeting C follow-up against approved baseline
            fu_res = client.post(
                f"/projects/{pid}/followup",
                json={
                    "meeting_title": "Follow-up Meeting C",
                    "meeting_date": "2026-10-24",
                    "transcript_text": meeting_c,
                    "target_deadline": "2026-11-25",
                },
            )
            assert fu_res.status_code == 200
            v2 = fu_res.json()["versions"][0]
            assert v2["version"] == 2
            assert v2["status"] == "pending_approval"
            cr = v2["change_report"]
            assert cr is not None
            types = {c["change_type"] for c in cr["changes"]}
            assert "removed" in types
            assert "modified" in types
            assert "out_of_scope" in types
            assert "timeline_changed" in types
            assert any(c["requires_extra_quote"] for c in cr["changes"])
    finally:
        kb_srv.shutdown()


def test_knowledge_brain_unavailable_marks_needs_clarification(tmp_path: Path) -> None:
    kb_url, kb_srv = _start_mock_kb_server("down")
    try:
        app = create_app(db_path=str(tmp_path / "down.db"), kb_url=kb_url)
        meeting_b = (TASK3_ROOT / "transcripts" / "meeting_b_ecommerce.txt").read_text(encoding="utf-8")
        with TestClient(app) as client:
            r = client.post(
                "/projects/process",
                json={
                    "project_name": "ArtisanHome Checkout",
                    "client_name": "ArtisanHome",
                    "transcript_text": meeting_b,
                },
            )
            assert r.status_code == 200
            v1 = r.json()["versions"][0]
            assert all(f["classification"] == "needs_clarification" for f in v1["feasibility"])
    finally:
        kb_srv.shutdown()
