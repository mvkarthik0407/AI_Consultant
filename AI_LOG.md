# AI Coding Assistant Log (`AI_LOG.md`)

**Assistant Used:** Antigravity Agentic Coding Assistant (retained full session transcript).

## 5 Useful Prompts & Workflows Used
1. **Architecture & Contract Alignment:** Defined strict HTTP boundaries across Task 1 (`:8001` Python), Task 2 (`:8002` TypeScript on Node 26 `node:sqlite`), and Task 3 (`:8003` Python) before coding so zero internal Task 1 modules were imported by Tasks 2 or 3.
2. **Idempotent Resumable Ingestion Design:** Prompted for sitemap diffing (`new`, `changed`, `unchanged`, `removed`), `robots.txt` checking, exponential backoff on transient `429/5xx`, fail-fast on `404`, and transactional chunk replacement so restarts never duplicate vectors.
3. **20-Consecutive-Approval Safety Engine:** Designed exact normalized-text comparison (`isExactUneditedMatch`), automatic reset when a reviewer clicks Approve after editing text, and permanent human-review locks on refunds, complaints, quotes, and project requests.
4. **Baseline-Locked Scope Diffing:** Implemented `merge_and_diff_against_baseline()` so follow-up meetings compare strictly against the **human-approved baseline** (returning `HTTP 409` if unapproved) and flag out-of-scope additions for extra quotation.
5. **Evaluation-Driven Bug Hunting:** Built 20+ case evaluation scripts for all three tasks (`run_eval.py`, `run_eval.ts`) writing CSV telemetry to `shared-docs/`, exposing real parser, classification regex, and requirement-splitting defects.

## Example of Rejected AI-Generated Code & Why
- **What was generated:** In the first version of `task1-knowledge-brain/ingestion/parser.py`, the HTML walker used `lxml`'s `main_container.iter()` paired with `visited_tables.add(id(el))` and `ancestors = set(id(a) for a in el.iterancestors())` to avoid double-visiting nested `<li>` and `<td>` elements.
- **Why it was rejected:** Running `pytest` (`test_html_parser_strips_noise_and_keeps_structure`) caught that `<table>` blocks were silently dropped from `raw_text`! Because `lxml` wrapper objects created during iteration are garbage-collected immediately, storing `id(el)` allowed Python memory addresses to collide with transient ancestor wrappers in `iterancestors()`.
- **Fix applied:** Rejected the `id()` tracking approach and replaced it with a clean recursive DOM traversal `_walk(node)` that handles `table`, `ul`/`ol`, `p`, headings, and `img` deterministically with zero wrapper-lifetime bugs.
