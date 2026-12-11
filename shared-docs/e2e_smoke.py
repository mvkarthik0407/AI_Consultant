"""End-to-end integration smoke test across live Task 1 (:8001), Task 2 (:8002), and Task 3 (:8003)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[1]


def wait_ok(url: str, timeout: float = 45.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"Service did not become healthy at {url}")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        env = os.environ.copy()
        env["LLM_MODE"] = "mock"
        env["KNOWLEDGE_BRAIN_PORT"] = "8101"
        env["KNOWLEDGE_BRAIN_URL"] = "http://127.0.0.1:8101"
        env["INBOX_AGENT_PORT"] = "8102"
        env["MEETING_SCOPE_PORT"] = "8103"
        env["KB_DB_PATH"] = str(tmp_dir / "kb.db")
        env["INBOX_DB_PATH"] = str(tmp_dir / "inbox.db")
        env["SCOPE_DB_PATH"] = str(tmp_dir / "scope.db")
        env["KB_ASSETS_DIR"] = str(tmp_dir / "assets")

        p1 = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8101"],
            cwd=ROOT / "task1-knowledge-brain",
            env=env,
        )
        try:
            h1 = wait_ok("http://127.0.0.1:8101/health")
            p2 = subprocess.Popen(
                ["node", "src/server.ts"],
                cwd=ROOT / "task2-inbox-agent",
                env=env,
            )
            p3 = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8103"],
                cwd=ROOT / "task3-meeting-to-scope",
                env=env,
            )
        except Exception:
            p1.terminate()
            raise

        try:
            h2 = wait_ok("http://127.0.0.1:8102/health")
            h3 = wait_ok("http://127.0.0.1:8103/health")
            assert h1["status"] == "ok"
            assert h2["knowledge_brain_connected"] is True
            assert h3["knowledge_brain_connected"] is True

            # Seed Task 1
            seed = httpx.post("http://127.0.0.1:8101/demo/seed", timeout=15.0).json()
            assert seed["added"] == 10

            # Task 2 calls live Task 1
            em = httpx.post("http://127.0.0.1:8102/emails/EM-001/process", json={}, timeout=15.0).json()
            assert em["kbUnavailable"] is False
            assert em["draft"]["knowledge_status"] == "answered"
            assert "12000031001-upload-website-logo" in em["draft"]["retrieved_sources_json"]

            rev = httpx.post(
                "http://127.0.0.1:8102/emails/EM-001/review",
                json={"draft_id": em["draft"]["draft_id"], "action": "approve", "idempotency_key": "e2e_1"},
                timeout=10.0,
            ).json()
            assert rev["draft"]["approval_outcome"] == "approved_unedited"

            # Task 3 calls live Task 1, approves baseline, runs follow-up diff
            ma = (ROOT / "task3-meeting-to-scope" / "transcripts" / "meeting_a_website.txt").read_text(encoding="utf-8")
            mc = (ROOT / "task3-meeting-to-scope" / "transcripts" / "meeting_c_followup.txt").read_text(encoding="utf-8")
            pr = httpx.post(
                "http://127.0.0.1:8103/projects/process",
                json={"project_name": "GreenLeaf E2E", "client_name": "GreenLeaf", "transcript_text": ma, "target_deadline": "2026-12-15"},
                timeout=20.0,
            ).json()
            pid = pr["project"]["project_id"]
            assert any(f["classification"] == "existing_configuration" for f in pr["versions"][0]["feasibility"])

            httpx.post(
                f"http://127.0.0.1:8103/projects/{pid}/approve",
                json={"version": 1, "reviewer_name": "E2E Tester"},
                timeout=10.0,
            ).raise_for_status()

            fu = httpx.post(
                f"http://127.0.0.1:8103/projects/{pid}/followup",
                json={"transcript_text": mc, "target_deadline": "2026-11-25"},
                timeout=20.0,
            ).json()
            cr = fu["versions"][0]["change_report"]
            assert cr is not None and len(cr["changes"]) >= 4

            print("E2E SMOKE TEST PASSED: Task 1 (:8101) <-> Task 2 (:8102) & Task 3 (:8103) verified end-to-end!")
        finally:
            for p in (p3, p2, p1):
                if p.poll() is None:
                    p.terminate()
            for p in (p3, p2, p1):
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()


if __name__ == "__main__":
    main()
