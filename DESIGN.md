# System Design — AI Tech Consultant

## 1. Business Problem & Architectural Thesis
Small software and web consulting firms face a structural margin compression: clients expect software changes and integrations in days rather than weeks, and at a fraction of historical pricing. Writing code is no longer the primary bottleneck—the real operational drag comes from three repetitive knowledge workflows:
1. **Product Knowledge Lookup:** Support and delivery staff search hundreds of evolving help articles and screenshots for exact UI settings, billing rules, and platform limitations.
2. **Customer Inbox Triage & Drafting:** Staff classify incoming emails, hunt for product facts, write consistent replies, avoid unauthorized commercial/refund commitments, and track follow-ups.
3. **Meeting-to-Scope Conversion:** Consultants turn ambiguous client transcripts (*"make search better"*) into structured requirements, verify whether native product settings already solve the request, produce Low/Likely/High estimates, draft proposals, and control scope creep during follow-up meetings.

Instead of building three isolated chatbots that duplicate retrieval logic and drift out of sync, the system implements **one shared Knowledge Brain API (Task 1)** consumed over HTTP by two independent downstream applications (**Task 2 Inbox Agent** and **Task 3 Meeting-to-Scope**).

## 2. Implemented Architecture

```mermaid
flowchart LR
    UI["Unified Web UI (Next.js :3000)"] --> T1["Task 1: Knowledge Brain (Python FastAPI :8001)"]
    UI --> T2["Task 2: Inbox Agent (TypeScript Node :8002)"]
    UI --> T3["Task 3: Meeting to Scope (Python FastAPI :8003)"]

    T2 -->|"HTTP POST /query"| T1
    T3 -->|"HTTP POST /query"| T1

    T1 --> DB1[("SQLite + FTS5 + Vectors")]
    T1 --> SITEMAP["Sitemap / HTML / Vision Ingestion"]
    T2 --> DB2[("SQLite: Emails, Drafts, Feedback, Autonomy")]
    T3 --> DB3[("SQLite: Projects, Baselines, Versions, Audit")]
```

### Why Task 1 Is an Isolated HTTP Service
- **Single Source of Truth:** Daily sitemap updates, article removals, and human expert resolutions immediately propagate to both support drafts (Task 2) and project feasibility checks (Task 3) without duplicating crawling, chunking, or vector indexes.
- **Language Independence:** Task 2 runs in TypeScript (Node 26) and Task 3 runs in Python, communicating with Task 1 solely through documented JSON REST contracts (`POST /query`, `GET /health`, `POST /escalations`).
- **Explicit Failure Isolation:** Both downstream clients implement timeouts, bounded retries, and degraded states (`unavailable: true` in Task 2; `needs_clarification` in Task 3) so neither application fabricates product behavior if Task 1 is unreachable.

## 3. Component Design

### Task 1 — Knowledge Brain (`task1-knowledge-brain/`)
- **Sitemap Diff & Resumable Polite Crawler (`ingestion/sitemap.py`, `ingestion/crawler.py`):** Recursively parses `<urlset>` and `<sitemapindex>`, normalizes and deduplicates URLs, checks `robots.txt`, limits concurrency (`asyncio.Semaphore`) with per-request delays, retries transient `429/5xx` errors with exponential backoff, fails fast on `404/403/410`, and checkpoints every URL in `ingestion_manifest` so interrupted jobs resume from pending/failed entries. Missing URLs on full sync are marked `removed` and deactivated across `articles`, `chunks`, `chunks_fts`, and `images`.
- **Clean Parser & Multimodal Vision (`ingestion/parser.py`, `multimodal/vision.py`):** Strips `<nav>`, `<header>`, `<footer>`, `<aside>`, scripts, and ads via `lxml.html` recursive traversal; extracts headings, ordered lists, tables with headers, and image positions with surrounding context. Downloads images and extracts visible UI labels/toggles via Claude Vision, explicitly recording `uncertain=True` if an image is illegible rather than inventing labels.
- **Chunking & Hybrid Retrieval (`retrieval/chunker.py`, `retrieval/embeddings.py`, `retrieval/search.py`):** Supports `heading_aware` (default, keeps prerequisites and table headers intact) and `fixed_window` strategies. Indexes both text chunks and dedicated `image_context` chunks. Hybrid retrieval combines L2-normalized dense cosine similarity (`local-hashed-ngram-384` or `fastembed` ONNX) with SQLite FTS5 BM25 via Reciprocal Rank Fusion (RRF) and title/heading overlap bonus.
- **Grounded RAG & Escalations (`rag/pipeline.py`):** Isolates retrieved evidence inside XML `<source_document>` tags with anti-injection instructions, enforces source citations, abstains below `kb_min_retrieval_score` (`0.12`), creates human escalation tasks, and indexes approved `global` expert resolutions back into retrieval as versioned records.

### Task 2 — Inbox Agent (`task2-inbox-agent/`)
- **Pipeline (`src/email/classifier.ts`, `src/email/pipeline.ts`, `src/drafting/drafter.ts`):** Classifies incoming emails into 7 categories (`how_to`, `troubleshooting`, `project_request`, `refund_cancellation`, `complaint`, `quote_request`, `follow_up`), detects prompt-injection patterns, queries Task 1 over HTTP, and produces structured JSON drafts validated at runtime.
- **Versioned Prompts & Feedback (`src/drafting/prompts.ts`, `src/feedback/store.ts`):** Maintains rollback-capable prompt templates (`v1.0`, `v1.1`). Records original email, predicted category, retrieved sources, generated draft, human-edited text, final sent reply, and correction reasons. Protects PII in `sent_audit_log` via masked emails (`maskEmail`) and prevents duplicate sends via `idempotency_key`.
- **20-Consecutive-Approval Autonomy Rule (`src/feedback/autonomy.ts`):** Compares `generated_draft` against `final_sent_reply` using whitespace-normalized exact comparison (`isExactUneditedMatch`)—not button clicks alone. Any edit, rejection, or safety failure resets the category counter to `0` and disables autonomy immediately. Protected categories (`refund_cancellation`, `complaint`, `project_request`, `quote_request`) and high-risk/injection/missing-KB emails are permanently locked to human review.

### Task 3 — Meeting to Scope (`task3-meeting-to-scope/`)
- **Multi-Agent Pipeline (`agents/`):**
  1. `transcript_analyst.py`: Splits long transcripts at speaker/line boundaries with overlap, extracts structured requirements with verbatim speaker/timestamp quotes, separates client facts from agent inferences, and flags vague wishes (`status="unclear"`).
  2. `feasibility_agent.py`: Queries Task 1 API per requirement and classifies into `existing_configuration`, `existing_with_limitation`, `potential_custom_development`, or `needs_clarification`.
  3. `scope_agent.py`: Builds Scope of Work with testable acceptance criteria, explicit exclusions, assumptions, and open questions.
  4. `estimation_agent.py`: Decomposes deliverables into engineering tasks with Low/Likely/High hour ranges and configurable USD pricing (`$125/hr` default).
  5. `proposal_agent.py`: Generates client-ready Markdown proposals with consistency checks (never guaranteeing `needs_clarification` items).
- **Baseline Scope Diff & Approval Gate (`scope_diff/comparator.py`, `app/main.py`):** Blocks proposal export (`HTTP 409`) and follow-up diffing (`HTTP 409`) until a human approves a baseline version. Compares follow-up transcripts (Meeting C) strictly against the **approved baseline**, flagging `removed`, `modified`, `out_of_scope` (extra quote required), and `timeline_changed` items with hour deltas.

## 4. Storage & Model Choices
- **SQLite + WAL + FTS5:** Selected over PostgreSQL+pgvector for zero-Docker, single-command reproducibility while preserving ACID transactions, full-text BM25 (`porter unicode61`), and independent per-service databases (`knowledge_brain.db`, `inbox_agent.db`, `meeting_scope.db`).
- **Fixed-Dimension Embeddings (`local-hashed-ngram-384` / `fastembed`):** Unlike corpus-dependent `TruncatedSVD`, fixed-dimension word+char n-gram projections remain invariant under daily incremental additions/deletions, avoiding full re-indexing.
- **Claude Model Routing:** Designed around `claude-3-5-haiku-20241022` (fast/low-cost classification, vision extraction, routine how-to drafting) and `claude-sonnet-4-20250514` (complex RAG synthesis, multi-agent scope reasoning), with a deterministic local mock fallback when `ANTHROPIC_API_KEY` is unset.

## 5. Deliberately Deferred Features, Limitations & Next Steps
- **Deferred:** Real IMAP/SMTP email transport (simulated with idempotent `sent_audit_log`), multi-tenant auth/RBAC, and automated Playwright browser verification.
- **Limitations:** Offline mock mode evaluates pipeline logic, schema compliance, retrieval, and heuristic classification without live Anthropic semantic reasoning; live Brilliant Directories crawling of all hundreds of sitemap URLs requires running `POST /ingestion/run` with network access and `ANTHROPIC_API_KEY` for Vision extraction.
- **Next Steps:** Run full live crawl + live Haiku vs. Sonnet A/B benchmarks on `EVALS.md`, add `fastembed` ONNX embeddings in production, and connect Gmail/HelpScout webhooks to Task 2.
