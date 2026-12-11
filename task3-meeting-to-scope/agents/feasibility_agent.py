"""Agent 2: Product Feasibility Agent calling Task 1 Knowledge Brain API."""

from __future__ import annotations

import json
import re

from app.knowledge_client import KBQueryResponse, KnowledgeBrainClient
from app.llm import call_claude_agent
from app.models import FeasibilityFinding, StructuredRequirement


FEASIBILITY_SYSTEM = """You are the Product Feasibility Agent.
Given a client requirement and evidence retrieved from the Task 1 Knowledge Brain API, classify product feasibility into ONE of:
- existing_configuration: Product natively supports this through settings/admin config
- existing_with_limitation: Product supports part of it, with documented limitations
- potential_custom_development: Product does not natively support this; custom widget/integration/code needed
- needs_clarification: Knowledge Brain returned insufficient_evidence or was unavailable (NEVER assume a feature does not exist purely from missing docs!)

Respond strictly in JSON: { "classification": string, "summary": string, "notes": string }"""


def _heuristic_classify(req: StructuredRequirement, kb: KBQueryResponse) -> dict:
    if kb.unavailable:
        return {
            "classification": "needs_clarification",
            "summary": f"Knowledge Brain unavailable ({kb.error}); requires manual product verification before estimating.",
            "notes": "Do not assume custom development until Knowledge Brain is reachable.",
        }
    if kb.status == "insufficient_evidence" or kb.needs_human or not kb.sources:
        return {
            "classification": "needs_clarification",
            "summary": f"Insufficient documentation evidence (Escalation: {kb.escalation_id or 'pending'}); requires human product specialist check.",
            "notes": "Missing search result does not prove the feature does not exist.",
        }

    ans = (kb.answer + " " + req.title).lower()
    if any(
        k in kb.answer.lower()
        for k in (
            "not supported natively",
            "does not include a native",
            "not built-in",
            "require custom",
            "requires custom",
            "external e-commerce",
            "custom widget",
            "custom integration",
            "custom server middleware",
        )
    ) or any(
        k in req.title.lower()
        for k in ("ai natural-language", "semantic search", "map-split", "gesture drawer", "price-range slider", "multi-item", "ups shipping", "split-vendor", "erp")
    ):
        return {
            "classification": "potential_custom_development",
            "summary": f"Not supported natively per Knowledge Brain ({kb.sources[0].get('title', 'docs')}); requires custom development or external integration.",
            "notes": kb.answer[:240],
        }

    if "limitation" in ans or "requires a valid google maps" in ans or "20 mb" in ans:
        return {
            "classification": "existing_with_limitation",
            "summary": f"Supported via built-in settings with documented prerequisite/limitation ({kb.sources[0].get('title', 'docs')}).",
            "notes": kb.answer[:240],
        }

    return {
        "classification": "existing_configuration",
        "summary": f"Supported natively via built-in configuration ({kb.sources[0].get('title', 'docs')}) — avoids unnecessary custom coding.",
        "notes": kb.answer[:240],
    }


async def check_requirements_feasibility(
    requirements: list[StructuredRequirement],
    kb_client: KnowledgeBrainClient,
    *,
    model: str | None = None,
) -> tuple[list[FeasibilityFinding], list[StructuredRequirement], float, float]:
    """Query Task 1 Knowledge Brain for each active requirement and classify feasibility."""
    findings: list[FeasibilityFinding] = []
    updated_reqs: list[StructuredRequirement] = []
    total_latency = 0.0
    total_cost = 0.0

    for req in requirements:
        if req.title.upper().startswith("REMOVE:"):
            updated_reqs.append(req)
            continue

        query_q = f"Does Brilliant Directories natively support: {req.title}? Details: {req.description[:250]}"
        kb_res = await kb_client.query(query_q, top_k=4)

        llm_res = await call_claude_agent(
            system=FEASIBILITY_SYSTEM,
            user_prompt=(
                f"Requirement ({req.req_id}): {req.title}\nDescription: {req.description}\n\n"
                f"Knowledge Brain Status: {kb_res.status} (unavailable={kb_res.unavailable}, needs_human={kb_res.needs_human})\n"
                f"Answer: {kb_res.answer}\nSources: {json.dumps(kb_res.sources)}"
            ),
            mock_fn=lambda r=req, k=kb_res: json.dumps(_heuristic_classify(r, k)),
            model=model,
            max_tokens=450,
        )
        total_latency += llm_res.latency_ms
        total_cost += llm_res.cost_usd

        try:
            m = re.search(r"\{[\s\S]*\}", llm_res.text)
            parsed = json.loads(m.group(0) if m else llm_res.text)
        except json.JSONDecodeError:
            parsed = _heuristic_classify(req, kb_res)

        valid_cls = {
            "existing_configuration",
            "existing_with_limitation",
            "potential_custom_development",
            "needs_clarification",
        }
        cls_val = parsed.get("classification", "needs_clarification")
        if cls_val not in valid_cls:
            cls_val = "needs_clarification"
        if kb_res.unavailable:
            cls_val = "needs_clarification"

        evidence_urls = [str(s.get("url", "")) for s in kb_res.sources if s.get("url")]
        finding = FeasibilityFinding(
            req_id=req.req_id,
            classification=cls_val,
            summary=str(parsed.get("summary", "")),
            evidence_urls=evidence_urls,
            kb_status="unavailable" if kb_res.unavailable else kb_res.status,
            notes=str(parsed.get("notes", "")),
        )
        findings.append(finding)

        req_copy = req.model_copy(update={"existing_solution": cls_val})
        updated_reqs.append(req_copy)

    return findings, updated_reqs, round(total_latency, 2), round(total_cost, 6)
