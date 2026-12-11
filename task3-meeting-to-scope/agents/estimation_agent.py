"""Agent 4: Estimation Agent generating task breakdowns with low/likely/high hours and configurable pricing."""

from __future__ import annotations

import json
import re

from app.config import settings
from app.llm import call_claude_agent
from app.models import DeliverableItem, EstimationSummary, FeasibilityFinding, ScopeOfWork, StructuredRequirement, TaskEstimate


ESTIMATION_SYSTEM = """You are the Estimation Agent for a software consulting team.
Break each deliverable into realistic engineering tasks with Low, Likely, and High hour estimates.
Rules:
1. Built-in configuration deliverables ('configuration') should cost far fewer hours (typically 1.5 - 5h total) than custom engineering ('custom_development').
2. Unverified/unclear items ('investigation') must include a dedicated clarification/spike task and carry high uncertainty.
3. Never invent a single-point fixed commitment when uncertainty is high; expose low/likely/high ranges and assumptions.
4. Respond strictly in JSON: { "tasks": [{task_id, req_id, task_name, category, low_hours, likely_hours, high_hours, reasoning, assumptions, dependencies, uncertainty}] }"""


def _heuristic_tasks(
    scope: ScopeOfWork,
    findings: list[FeasibilityFinding],
) -> list[dict]:
    fmap = {f.req_id: f for f in findings}
    rmap = {r.req_id: r for r in scope.agreed_requirements}
    tasks: list[dict] = []
    t_idx = 1

    def add_task(
        req_id: str,
        name: str,
        cat: str,
        low: float,
        likely: float,
        high: float,
        reasoning: str,
        uncertainty: str,
        deps: list[str] | None = None,
    ) -> None:
        nonlocal t_idx
        tasks.append(
            {
                "task_id": f"TSK-{t_idx:03d}",
                "req_id": req_id,
                "task_name": name,
                "category": cat,
                "low_hours": low,
                "likely_hours": likely,
                "high_hours": high,
                "reasoning": reasoning,
                "assumptions": ["Staging environment accessible", "Existing theme compatibility"],
                "dependencies": deps or [],
                "uncertainty": uncertainty,
            }
        )
        t_idx += 1

    for deliv in scope.deliverables:
        f = fmap.get(deliv.req_id)
        req = rmap.get(deliv.req_id)
        deps = req.dependencies if req else []

        if deliv.approach == "configuration":
            add_task(
                deliv.req_id,
                f"Configure & verify: {deliv.title}",
                "configuration",
                1.5,
                2.5,
                4.0,
                f"Knowledge Brain confirmed built-in settings ({f.summary if f else 'native config'}); no custom code required.",
                "low",
                deps,
            )
            add_task(
                deliv.req_id,
                f"QA & cache verification: {deliv.title}",
                "testing",
                0.5,
                1.0,
                1.5,
                "Smoke test configuration across desktop/mobile and confirm cache refresh.",
                "low",
            )
        elif deliv.approach == "investigation":
            add_task(
                deliv.req_id,
                f"Discovery spike & API spec review: {deliv.title}",
                "clarification",
                3.0,
                5.0,
                9.0,
                "Requirement is unclear or missing verified product evidence/external specs; discovery required before build commitment.",
                "high",
                deps,
            )
            add_task(
                deliv.req_id,
                f"Prototype integration & error handling: {deliv.title}",
                "integration",
                4.0,
                8.0,
                14.0,
                "Provisional implementation placeholder subject to discovery spike outcome.",
                "high",
                deps,
            )
        else:
            # Custom development broken cleanly across layers
            add_task(
                deliv.req_id,
                f"Technical design & acceptance alignment: {deliv.title}",
                "clarification",
                2.0,
                3.0,
                5.0,
                "Define data contracts, widget boundaries, and acceptance criteria.",
                "medium",
                deps,
            )
            add_task(
                deliv.req_id,
                f"Backend/API logic: {deliv.title}",
                "backend",
                6.0,
                10.0,
                16.0,
                f"Custom backend/middleware required ({f.summary if f else 'not native'}).",
                "medium",
                deps,
            )
            add_task(
                deliv.req_id,
                f"Frontend widget/UI: {deliv.title}",
                "frontend",
                4.0,
                7.0,
                12.0,
                "Build responsive UI components and integrate with backend APIs.",
                "medium",
            )
            add_task(
                deliv.req_id,
                f"Automated & acceptance testing: {deliv.title}",
                "testing",
                2.5,
                4.0,
                6.5,
                "End-to-end integration tests, edge-case validation, and staging UAT support.",
                "medium",
            )

    # Deployment & documentation buffer
    if scope.deliverables:
        add_task(
            "GENERAL",
            "Staging deployment, release checklist & admin handoff docs",
            "deployment",
            2.0,
            3.0,
            5.0,
            "Standard release verification, rollback check, and client documentation.",
            "low",
        )
    return tasks


async def estimate_effort(
    *,
    scope: ScopeOfWork,
    findings: list[FeasibilityFinding],
    hourly_rate: float | None = None,
    model: str | None = None,
) -> tuple[EstimationSummary, list[StructuredRequirement], float, float]:
    rate = hourly_rate if hourly_rate is not None else settings.scope_hourly_rate_usd
    currency = settings.scope_currency
    tax_rate = settings.scope_tax_rate

    res = await call_claude_agent(
        system=ESTIMATION_SYSTEM,
        user_prompt=json.dumps(
            {
                "deliverables": [d.model_dump() for d in scope.deliverables],
                "feasibility": [f.model_dump() for f in findings],
            },
            indent=2,
        ),
        mock_fn=lambda: json.dumps({"tasks": _heuristic_tasks(scope, findings)}),
        model=model,
        max_tokens=2000,
    )

    try:
        m = re.search(r"\{[\s\S]*\}", res.text)
        raw = json.loads(m.group(0) if m else res.text)
        raw_tasks = raw.get("tasks") or _heuristic_tasks(scope, findings)
    except json.JSONDecodeError:
        raw_tasks = _heuristic_tasks(scope, findings)

    tasks = [TaskEstimate(**t) for t in raw_tasks]
    low_sum = round(sum(t.low_hours for t in tasks), 1)
    likely_sum = round(sum(t.likely_hours for t in tasks), 1)
    high_sum = round(sum(t.high_hours for t in tasks), 1)

    mult = 1.0 + tax_rate
    summary = EstimationSummary(
        tasks=tasks,
        total_low_hours=low_sum,
        total_likely_hours=likely_sum,
        total_high_hours=high_sum,
        hourly_rate=rate,
        currency=currency,
        tax_rate=tax_rate,
        estimated_cost_low=round(low_sum * rate * mult, 2),
        estimated_cost_likely=round(likely_sum * rate * mult, 2),
        estimated_cost_high=round(high_sum * rate * mult, 2),
        pricing_note=(
            f"Non-binding range estimate at {currency} {rate:.2f}/hr (tax {tax_rate*100:.1f}%). "
            "Requires human consultant approval before issuing as a commercial quote."
        ),
    )

    updated_reqs = [
        r.model_copy(
            update={
                "estimate_status": "needs_review"
                if r.existing_solution == "needs_clarification" or r.status == "unclear"
                else "estimated"
            }
        )
        for r in scope.agreed_requirements
    ]

    return summary, updated_reqs, res.latency_ms, res.cost_usd
