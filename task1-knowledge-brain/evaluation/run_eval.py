"""Evaluation runner for Task 1: Knowledge Brain across retrieval modes and Claude models."""

from __future__ import annotations

import asyncio
import csv
import json
import statistics
import sys
import time
from pathlib import Path

TASK1_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = TASK1_ROOT.parent
if str(TASK1_ROOT) not in sys.path:
    sys.path.insert(0, str(TASK1_ROOT))

from app.config import settings
from app.db import Database
from app.llm import ClaudeClient
from app.models import QueryRequest
from app.seed_sample_kb import seed_sample_corpus
from rag.pipeline import answer_question
from retrieval.embeddings import EmbeddingEngine


async def evaluate(db_path: Path, models: list[str], retrieval_modes: list[str]) -> list[dict]:
    dataset_path = TASK1_ROOT / "evaluation" / "dataset.json"
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))

    db = Database(db_path)
    embedder = EmbeddingEngine()
    seed_sample_corpus(db, embedder)
    llm = ClaudeClient()

    rows: list[dict] = []
    for model in models:
        for mode in retrieval_modes:
            for case in cases:
                t0 = time.perf_counter()
                try:
                    resp = await answer_question(
                        db,
                        embedder,
                        llm,
                        QueryRequest(
                            question=case["question"],
                            retrieval_mode=mode,
                            model=model,
                            auto_escalate=False,
                            caller="eval",
                        ),
                    )
                    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
                    status_ok = resp.status == case["expected_status"]

                    citation_ok = True
                    if case["expected_url_substring"]:
                        citation_ok = any(
                            case["expected_url_substring"] in s.url for s in resp.sources
                        )

                    keywords_ok = True
                    if case["expected_keywords"]:
                        ans_lower = resp.answer.lower()
                        hits = sum(
                            1 for kw in case["expected_keywords"] if kw.lower() in ans_lower
                        )
                        keywords_ok = hits >= max(1, (len(case["expected_keywords"]) + 1) // 2)

                    passed = status_ok and citation_ok and keywords_ok
                    failure_reason = ""
                    if not status_ok:
                        failure_reason = f"status={resp.status} expected={case['expected_status']}"
                    elif not citation_ok:
                        failure_reason = f"missing expected citation '{case['expected_url_substring']}'"
                    elif not keywords_ok:
                        failure_reason = f"missing expected grounded keywords in answer"

                    rows.append(
                        {
                            "task": "knowledge",
                            "case_id": case["case_id"],
                            "category": case["category"],
                            "model": resp.model,
                            "retrieval_mode": mode,
                            "expected": case["expected_status"],
                            "actual": resp.status,
                            "citation_ok": citation_ok,
                            "keywords_ok": keywords_ok,
                            "quality": 1.0 if passed else 0.0,
                            "latency_ms": elapsed_ms,
                            "cost_usd": resp.cost_usd,
                            "passed": passed,
                            "failure_reason": failure_reason,
                        }
                    )
                except Exception as exc:
                    rows.append(
                        {
                            "task": "knowledge",
                            "case_id": case["case_id"],
                            "category": case["category"],
                            "model": model,
                            "retrieval_mode": mode,
                            "expected": case["expected_status"],
                            "actual": "error",
                            "citation_ok": False,
                            "keywords_ok": False,
                            "quality": 0.0,
                            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                            "cost_usd": 0.0,
                            "passed": False,
                            "failure_reason": str(exc),
                        }
                    )
    return rows


def main() -> None:
    eval_db = REPO_ROOT / "data" / "eval_task1.db"
    if eval_db.exists():
        eval_db.unlink()

    if settings.active_provider == "gemini":
        models = [settings.gemini_fast_model, settings.gemini_primary_model]
    else:
        models = [settings.claude_fast_model, settings.claude_primary_model]
    modes = ["hybrid", "semantic", "keyword"]
    rows = asyncio.run(evaluate(eval_db, models, modes))

    out_dir = REPO_ROOT / "shared-docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "task1_eval_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} Task 1 evaluation records to {csv_path}")
    for model in sorted({r["model"] for r in rows}):
        for mode in modes:
            sub = [r for r in rows if r["model"] == model and r["retrieval_mode"] == mode]
            passed = sum(1 for r in sub if r["passed"])
            lats = [r["latency_ms"] for r in sub]
            cost = sum(r["cost_usd"] for r in sub)
            print(
                f"  {model} | {mode:8s} | pass={passed}/{len(sub)} ({100*passed/len(sub):.1f}%) "
                f"| median_ms={statistics.median(lats):.2f} | cost=${cost:.5f}"
            )


if __name__ == "__main__":
    main()
