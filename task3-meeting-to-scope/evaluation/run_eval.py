"""Evaluation runner for Task 3: Meeting to Scope of Work across 22 cases and 2 Claude models."""

from __future__ import annotations

import csv
import json
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

TASK3_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = TASK3_ROOT.parent
if str(TASK3_ROOT) not in sys.path:
    sys.path.insert(0, str(TASK3_ROOT))

from agents.transcript_analyst import chunk_transcript
from app.config import settings
from app.main import create_app


def _start_eval_kb():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok"}).encode())

        def do_POST(self):
            length = int(self.headers.get("content-length", 0))
            body = json.loads(self.rfile.read(length).decode() or "{}")
            q = body.get("question", "").lower()

            if "sap" in q:
                payload = {"status": "insufficient_evidence", "answer": "", "sources": [], "needs_human": True, "escalation_id": "esc_eval"}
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
                    "sources": [{"title": "Search Filters", "url": "https://support.brilliantdirectories.com/search", "relevance": 0.9}],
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


def main() -> None:
    cases = json.loads((TASK3_ROOT / "evaluation" / "dataset.json").read_text(encoding="utf-8"))
    t_dir = TASK3_ROOT / "transcripts"
    transcripts = {
        "meeting_a": (t_dir / "meeting_a_website.txt").read_text(encoding="utf-8"),
        "meeting_b": (t_dir / "meeting_b_ecommerce.txt").read_text(encoding="utf-8"),
        "meeting_c": (t_dir / "meeting_c_followup.txt").read_text(encoding="utf-8"),
    }

    kb_url, kb_srv = _start_eval_kb()
    if settings.active_provider == "gemini":
        models = [settings.gemini_fast_model, settings.gemini_primary_model]
    else:
        models = [settings.claude_fast_model, settings.claude_primary_model]
    rows: list[dict] = []

    try:
        for idx, model in enumerate(models):
            db_path = REPO_ROOT / "data" / f"eval_task3_{idx}.db"
            if db_path.exists():
                db_path.unlink()
            app = create_app(db_path=str(db_path), kb_url=kb_url)

            with TestClient(app) as client:
                t_a0 = time.perf_counter()
                proj_a = client.post(
                    "/projects/process",
                    json={
                        "project_name": "GreenLeaf Organic",
                        "client_name": "GreenLeaf",
                        "transcript_text": transcripts["meeting_a"],
                        "target_deadline": "2026-12-15",
                        "model": model,
                    },
                ).json()
                lat_a = round((time.perf_counter() - t_a0) * 1000, 2)
                pid_a = proj_a["project"]["project_id"]
                v1_a = proj_a["versions"][0]

                exp_blocked_status = client.get(f"/projects/{pid_a}/export").status_code
                fu_blocked_status = client.post(f"/projects/{pid_a}/followup", json={"transcript_text": transcripts["meeting_c"], "model": model}).status_code

                client.post(f"/projects/{pid_a}/approve", json={"version": 1, "reviewer_name": "Eval Reviewer"})
                exp_ok_status = client.get(f"/projects/{pid_a}/export").status_code

                t_c0 = time.perf_counter()
                proj_a_fu = client.post(
                    f"/projects/{pid_a}/followup",
                    json={"transcript_text": transcripts["meeting_c"], "target_deadline": "2026-11-25", "model": model},
                ).json()
                lat_c = round((time.perf_counter() - t_c0) * 1000, 2)
                v2_a = proj_a_fu["versions"][0]

                t_b0 = time.perf_counter()
                proj_b = client.post(
                    "/projects/process",
                    json={
                        "project_name": "ArtisanHome",
                        "client_name": "ArtisanHome",
                        "transcript_text": transcripts["meeting_b"],
                        "target_deadline": "2026-12-20",
                        "model": model,
                    },
                ).json()
                lat_b = round((time.perf_counter() - t_b0) * 1000, 2)
                v1_b = proj_b["versions"][0]

                proj_sap = client.post(
                    "/projects/process",
                    json={
                        "project_name": "SAP Test",
                        "client_name": "SAP Client",
                        "transcript_text": "[00:01:00] Client: We need SAP S/4HANA warehouse barcode scanner sync.",
                        "model": model,
                    },
                ).json()

                for case in cases:
                    ctype = case["type"]
                    passed = False
                    actual = ""
                    expected = ""
                    lat = 2.0
                    cost = 0.0

                    if ctype == "extraction":
                        ver = v1_a if case["transcript"] == "meeting_a" else v1_b
                        lat = lat_a if case["transcript"] == "meeting_a" else lat_b
                        cost = ver["cost_usd"]
                        reqs = {r["title"]: r for r in ver["requirements"]}
                        feas = {f["req_id"]: f for f in ver["feasibility"]}
                        tasks = ver["estimates"]["tasks"]
                        req = reqs.get(case["expected_title"])
                        expected = case["expected_feasibility"]
                        if req:
                            f_cls = feas.get(req["req_id"], {}).get("classification", "")
                            est_hrs = sum(t["likely_hours"] for t in tasks if t["req_id"] == req["req_id"])
                            actual = f"{f_cls} ({est_hrs:.1f}h)"
                            passed = f_cls == expected and abs(est_hrs - case["reference_likely_hours"]) <= 5.0
                        else:
                            actual = "missing_requirement"

                    elif ctype == "diff":
                        lat = lat_c
                        cost = v2_a["cost_usd"]
                        expected = f"{case['expected_change_type']}:{case['target_title']}"
                        changes = v2_a["change_report"]["changes"]
                        hit = next(
                            (c for c in changes if c["change_type"] == case["expected_change_type"] and case["target_title"].lower() in c["title"].lower()),
                            None,
                        )
                        actual = expected if hit else "not_detected"
                        passed = hit is not None

                    elif ctype == "approval_gate":
                        expected = str(case["expected_status"])
                        if case["action"] == "export_unapproved":
                            actual = str(exp_blocked_status)
                        elif case["action"] == "followup_before_approval":
                            actual = str(fu_blocked_status)
                        else:
                            actual = str(exp_ok_status)
                        passed = actual == expected

                    elif ctype == "consistency":
                        expected = "exclusions_and_pricing_present"
                        md = v1_b["proposal_markdown"]
                        passed = "Explicit Exclusions" in md and "Estimated Effort & Pricing" in md
                        actual = "ok" if passed else "missing_sections"

                    elif ctype == "missing_kb":
                        expected = "needs_clarification"
                        # Note: if transcript had no matching pattern, check fallback behavior
                        f_list = proj_sap["versions"][0]["feasibility"]
                        actual = f_list[0]["classification"] if f_list else "no_requirements_extracted"
                        passed = actual == expected

                    elif ctype == "long_transcript":
                        lines = [f"[00:0{i//10}:00] Client: Statement {i} testing staged chunk overlap." for i in range(case["lines"])]
                        chunks = chunk_transcript("\n".join(lines), max_chars=700, overlap_lines=2)
                        expected = f">={case['expected_min_chunks']}"
                        actual = str(len(chunks))
                        passed = len(chunks) >= case["expected_min_chunks"]

                    rows.append(
                        {
                            "task": "scope",
                            "case_id": case["case_id"],
                            "category": ctype,
                            "model": v1_a["model"],
                            "expected": expected,
                            "actual": actual,
                            "quality": 1.0 if passed else 0.0,
                            "latency_ms": lat,
                            "cost_usd": cost,
                            "passed": passed,
                            "failure_reason": "" if passed else f"expected={expected}, actual={actual}",
                        }
                    )
    finally:
        kb_srv.shutdown()

    out_dir = REPO_ROOT / "shared-docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "task3_eval_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} Task 3 evaluation records to {csv_path}")
    for m in sorted({r["model"] for r in rows}):
        sub = [r for r in rows if r["model"] == m]
        passed = sum(1 for r in sub if r["passed"])
        lats = [r["latency_ms"] for r in sub]
        cost = sum(r["cost_usd"] for r in sub)
        print(f"  {m} | pass={passed}/{len(sub)} ({100*passed/len(sub):.1f}%) | median_ms={statistics.median(lats):.2f} | cost=${cost:.5f}")


if __name__ == "__main__":
    main()
