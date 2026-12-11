"""Agent 1: Staged long-transcript analyst extracting requirements, quotes, and contradictions."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.llm import call_claude_agent
from app.models import StructuredRequirement


ANALYST_SYSTEM = """You are the Transcript Analyst agent for a software consulting team.
Extract concrete requirements, constraints, target dates, and open questions from <transcript_chunk>.
Rules:
1. Distinguish explicit client statements (inferred_by_agent=false) from consultant inferences (inferred_by_agent=true).
2. Preserve verbatim source_quote, speaker, and timestamp when present.
3. Mark vague wishes ("maybe add AI") as status="unclear" rather than confirmed commitments.
4. Respond strictly in JSON with keys:
   - requirements: list[{title, description, source_quote, speaker, timestamp, status, priority, inferred_by_agent, dependencies}]
   - open_questions: list[string]
   - target_deadline: string | null
"""


def chunk_transcript(transcript_text: str, max_chars: int = 2400, overlap_lines: int = 2) -> list[str]:
    """Split long transcripts at line/speaker boundaries with overlap."""
    lines = [ln.strip() for ln in transcript_text.splitlines() if ln.strip()]
    if not lines:
        return []
    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for ln in lines:
        if buf and buf_len + len(ln) + 1 > max_chars:
            chunks.append("\n".join(buf))
            buf = buf[-overlap_lines:] if overlap_lines > 0 else []
            buf_len = sum(len(x) + 1 for x in buf)
        buf.append(ln)
        buf_len += len(ln) + 1
    if buf:
        chunks.append("\n".join(buf))
    return chunks


def _parse_speaker_line(line: str) -> tuple[str, str, str]:
    m = re.match(r"^\[([^\]]+)\]\s*([^:]+):\s*(.*)$", line.strip())
    if m:
        return m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
    return "", "", line.strip()


def _heuristic_extract_chunk(chunk_text: str) -> dict:
    reqs: list[dict] = []
    open_qs: list[str] = []
    deadline: str | None = None

    date_m = re.search(r"(?:by|before|target|deadline[^:]*:)\s*([A-Z][a-z]+\s+\d{1,2}|\d{4}-\d{2}-\d{2})", chunk_text, re.IGNORECASE)
    if date_m:
        deadline = date_m.group(1)

    lines = [ln.strip() for ln in chunk_text.splitlines() if ln.strip()]
    # Only extract from client turns or descriptive bullets if no speaker tags
    candidate_rules = [
        ("Category & Sub-Category Search Filters", r"category\s+and\s+sub-category\s+filters|search\s+filters", "must_have", "confirmed"),
        ("Location Radius Distance Search", r"radius\s+search|distance\s+radius|25\s+miles|zip\s+code", "must_have", "confirmed"),
        ("Mobile Homepage Search Bar", r"search\s+bar\s+visible|mobile\s+homepage", "must_have", "confirmed"),
        ("Mobile 1-Column Results Layout", r"1-column\s+mobile|one-column\s+mobile", "should_have", "confirmed"),
        ("Mobile Custom Map-Split Gesture Drawer", r"mobile\s+map-split|swipe\s+gestures|map\s+sheet", "must_have", "confirmed"),
        ("AI Natural-Language Semantic Search", r"ai\s+semantic\s+search|natural\s+language\s+ai|ai\s+search", "optional", "unclear"),
        ("Header Logo Update & Sticky Header", r"header\s+logo|sticky\s+header", "should_have", "confirmed"),
        ("Bulk CSV Member Import", r"bulk\s+import.*csv|3,000\s+vendor\s+listings", "must_have", "confirmed"),
        ("Custom Faceted Price-Range Sliders", r"price-range\s+slider|faceted.*slider", "must_have", "confirmed"),
        ("Multi-Item Shopping Cart Checkout", r"multi-item\s+shopping\s+cart|multi-item\s+cart", "must_have", "confirmed"),
        ("Real-Time UPS Shipping Rate Calculator", r"real-time\s+ups\s+shipping|ups\s+shipping\s+rates", "must_have", "unclear"),
        ("Stripe Payment & Failed Invoice Retry Sync", r"stripe.*webhook|failed\s+invoice\s+retries", "must_have", "confirmed"),
        ("Built-In Email Templates Customization", r"welcome\s+and\s+invoice-paid\s+email|merge\s+variables", "should_have", "confirmed"),
        ("Split-Vendor ERP Order Webhook Alerts", r"split-vendor\s+order\s+alert|erp\s+shipping\s+webhook", "must_have", "unclear"),
    ]

    seen_titles: set[str] = set()
    for ln in lines:
        ts, speaker, content = _parse_speaker_line(ln)
        if speaker and "consultant" in speaker.lower():
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", content) if s.strip()]
        for sent in sentences:
            low = sent.lower()
            is_removal = bool(re.search(r"\b(remove|drop|cut|don't need|no longer need)\b", low))
            matched_any = False

            for title, pat, prio, status in candidate_rules:
                if re.search(pat, low) and title not in seen_titles:
                    seen_titles.add(title)
                    matched_any = True
                    if is_removal:
                        reqs.append(
                            {
                                "title": f"REMOVE: {title}",
                                "description": f"Client requested removing '{title}' from scope.",
                                "source_quote": sent[:260],
                                "speaker": speaker or "Client",
                                "timestamp": ts,
                                "status": "confirmed",
                                "priority": prio,
                                "inferred_by_agent": False,
                                "dependencies": [],
                            }
                        )
                    else:
                        deps = []
                        if "radius" in low or "google maps" in low:
                            deps.append("Google Maps Places API Key from client")
                        if "ups" in low:
                            deps.append("UPS API credentials from logistics broker")
                        if "erp" in low:
                            deps.append("Finalized ERP webhook payload schema")
                        reqs.append(
                            {
                                "title": title,
                                "description": sent[:320],
                                "source_quote": sent[:260],
                                "speaker": speaker or "Client",
                                "timestamp": ts,
                                "status": "unclear" if ("maybe" in low or "pending" in low or "hasn't finalized" in low) else status,
                                "priority": prio,
                                "inferred_by_agent": False,
                                "dependencies": deps,
                            }
                        )

            # Generic fallback for unseen client requirements not in preset patterns
            if not matched_any and not is_removal and re.search(r"\b(we need|we want|require|sync|integrate|add|support)\b", low) and len(sent) > 15:
                short_title = re.sub(r"^(we need|we want to|we want|please)\s+", "", sent, flags=re.I).rstrip(".!?")[:70]
                if short_title and short_title.lower() not in seen_titles:
                    seen_titles.add(short_title.lower())
                    reqs.append(
                        {
                            "title": short_title,
                            "description": sent[:320],
                            "source_quote": sent[:260],
                            "speaker": speaker or "Client",
                            "timestamp": ts,
                            "status": "unclear" if "maybe" in low else "confirmed",
                            "priority": "must_have",
                            "inferred_by_agent": False,
                            "dependencies": [],
                        }
                    )

        low_line = content.lower()
        if "don't have the google maps" in low_line or "pending" in low_line or "hasn't finalized" in low_line:
            open_qs.append(f"Clarify external dependency mentioned by {speaker or 'Client'} ({ts or 'transcript'}): {content[:180]}")
        if "maybe" in low_line:
            open_qs.append(f"Confirm scope inclusion & acceptance criteria for tentative request: {content[:160]}")

    return {"requirements": reqs, "open_questions": open_qs, "target_deadline": deadline}


@dataclass
class TranscriptAnalysisResult:
    requirements: list[StructuredRequirement]
    open_questions: list[str]
    target_deadline: str | None
    chunk_count: int
    model: str
    latency_ms: float
    cost_usd: float


async def analyze_transcript(
    transcript_text: str,
    *,
    model: str | None = None,
) -> TranscriptAnalysisResult:
    """Staged chunked extraction + project-level merge & deduplication."""
    chunks = chunk_transcript(transcript_text)
    merged_reqs: list[dict] = []
    seen_titles: set[str] = set()
    open_questions: list[str] = []
    target_deadline: str | None = None
    total_latency = 0.0
    total_cost = 0.0
    used_model = model or "mock"

    for idx, ch in enumerate(chunks, 1):
        res = await call_claude_agent(
            system=ANALYST_SYSTEM,
            user_prompt=f"<transcript_chunk index='{idx}/{len(chunks)}'>\n{ch}\n</transcript_chunk>",
            mock_fn=lambda c=ch: json.dumps(_heuristic_extract_chunk(c)),
            model=model,
        )
        used_model = res.model
        total_latency += res.latency_ms
        total_cost += res.cost_usd

        try:
            m = re.search(r"\{[\s\S]*\}", res.text)
            parsed = json.loads(m.group(0) if m else res.text)
        except json.JSONDecodeError:
            parsed = _heuristic_extract_chunk(ch)

        if parsed.get("target_deadline") and not target_deadline:
            target_deadline = str(parsed["target_deadline"])

        for q in parsed.get("open_questions") or []:
            if q and q not in open_questions:
                open_questions.append(str(q))

        for r in parsed.get("requirements") or []:
            t = str(r.get("title", "")).strip()
            if not t or t.lower() in seen_titles:
                continue
            seen_titles.add(t.lower())
            merged_reqs.append(r)

    structured: list[StructuredRequirement] = []
    for i, r in enumerate(merged_reqs, 1):
        structured.append(
            StructuredRequirement(
                req_id=f"REQ-{i:03d}",
                title=str(r.get("title", f"Requirement {i}")),
                description=str(r.get("description", "")),
                source_quote=str(r.get("source_quote", "")),
                speaker=str(r.get("speaker", "")),
                timestamp=str(r.get("timestamp", "")),
                status=r.get("status", "confirmed") if r.get("status") in ("confirmed", "unclear", "disputed") else "confirmed",
                priority=r.get("priority", "must_have") if r.get("priority") in ("must_have", "should_have", "optional") else "must_have",
                inferred_by_agent=bool(r.get("inferred_by_agent", False)),
                existing_solution="to_be_checked",
                acceptance_criteria=f"Verify '{r.get('title', '')}' operates per agreed client acceptance criteria.",
                dependencies=[str(d) for d in (r.get("dependencies") or [])],
                estimate_status="not_estimated",
            )
        )

    return TranscriptAnalysisResult(
        requirements=structured,
        open_questions=open_questions,
        target_deadline=target_deadline,
        chunk_count=len(chunks),
        model=used_model,
        latency_ms=round(total_latency, 2),
        cost_usd=round(total_cost, 6),
    )
