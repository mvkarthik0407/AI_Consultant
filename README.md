# AI Tech Consultant

A unified 3-service applied AI platform built around a shared **Knowledge Brain** API (Python), powering an **Inbox Agent** (TypeScript) and a multi-agent **Meeting-to-Scope** system (Python), surfaced through a **Next.js** operator console.

## Architecture Overview
- **Task 1 — Knowledge Brain (`task1-knowledge-brain/`, Python FastAPI `:8001`):** Polite resumable sitemap crawler, HTML/table/image extractor, Claude Vision screenshot understanding, heading-aware chunking, hybrid retrieval (local dense vectors + SQLite FTS5 BM25 + RRF), grounded RAG with citations, prompt-injection isolation, daily incremental sync, and human expert escalations.
- **Task 2 — Inbox Agent (`task2-inbox-agent/`, TypeScript Node 26 `:8002`):** Calls Task 1 over HTTP, classifies 52 realistic customer emails across 7 categories, generates structured JSON drafts with versioned prompts (`v1.0`/`v1.1`), enforces financial/safety guardrails, logs human review feedback, and implements the auditable **20-consecutive-unedited-approval** autonomy rule.
- **Task 3 — Meeting to Scope (`task3-meeting-to-scope/`, Python FastAPI `:8003`):** Orchestrates 5 agents (Transcript Analyst, Task 1 Feasibility Agent, Scope Agent, Estimation Agent, Proposal Agent), compares follow-up meetings strictly against the **approved baseline**, flags out-of-scope requests, and enforces a human-approval export gate.
- **Unified Web UI (`ui/`, Next.js `:3000`):** Screens for Knowledge Chat, Inbox Review, and Scope Builder.

## Prerequisites & Configuration
- **Python 3.11+**, **Node.js 22+/26+**, `npm`
- Copy `.env.example` to `.env`:
  ```powershell
  Copy-Item .env.example .env
  ```
- Set `ANTHROPIC_API_KEY` **or** a free Google AI Studio `GEMINI_API_KEY` in `.env` for live LLM + Vision calls (`LLM_PROVIDER=auto` automatically picks whichever key is present; when neither key is set, services run in deterministic local fallback mode so all APIs, tests, and evaluations run offline).

Optional package installs (for fresh environments and the Next.js UI):
```powershell
pip install -r task1-knowledge-brain/requirements.txt
cd task2-inbox-agent; npm install; cd ..
cd ui; npm install; cd ..
```

## One-Command Startup
```powershell
python start.py
```
This starts Task 1 (`http://127.0.0.1:8001`), seeds the sample Brilliant Directories corpus if empty, starts Task 2 (`http://127.0.0.1:8002`), starts Task 3 (`http://127.0.0.1:8003`), and launches the Next.js UI (`http://127.0.0.1:3000`).

To crawl live Brilliant Directories articles (`https://support.brilliantdirectories.com/support/sitemap.xml`):
```powershell
curl -X POST "http://127.0.0.1:8001/ingestion/run?wait=true" -H "Content-Type: application/json" -d "{\"max_pages\": 20, \"process_images\": true}"
```

## Reproducible Tests & Evaluations
```powershell
# Unit & integration tests
python -m pytest task1-knowledge-brain/tests/test_knowledge_brain.py -v
node --test task2-inbox-agent/tests/inbox_agent.test.ts
python -m pytest task3-meeting-to-scope/tests/test_meeting_scope.py -v

# 20+ case evaluation benchmarks per task (writes CSVs to shared-docs/)
python task1-knowledge-brain/evaluation/run_eval.py
node task2-inbox-agent/src/evaluation/run_eval.ts
python task3-meeting-to-scope/evaluation/run_eval.py
```

## Supporting Documents
- [DESIGN.md](file:///d:/AI_Tech_Consultant/DESIGN.md) — System architecture, data models, storage/model choices, trade-offs
- [EVALS.md](file:///d:/AI_Tech_Consultant/EVALS.md) — Measured accuracy, retrieval, latency, cost, and failure analysis
- [AI_LOG.md](file:///d:/AI_Tech_Consultant/AI_LOG.md) — Real coding prompts and rejected AI output example
