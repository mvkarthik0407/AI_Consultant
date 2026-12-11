"""Agent 3: Scope of Work Agent generating deliverables, exclusions, and testable acceptance criteria."""

from __future__ import annotations

import json
import re

from app.llm import call_claude_agent
from app.models import DeliverableItem, FeasibilityFinding, ScopeOfWork, StructuredRequirement


SCOPE_SYSTEM = """You are the Scope of Work Agent.
Produce a clear, structured Scope of Work JSON from the confirmed/unclear requirements and Knowledge Brain feasibility findings.
Rules:
1. Never silently turn 'unclear' requirements into confirmed commitments; list unresolved items in open_questions_and_risks.
2. Every deliverable MUST have specific, testable acceptance_criteria (never vague like 'improve search').
3. Include explicit_exclusions so scope creep is prevented.
4. Respond strictly in JSON matching ScopeOfWork fields:
   project_objective, current_problem, proposed_solution,
   deliverables: [{deliverable_id, req_id, title, description, approach ("configuration"|"custom_development"|"investigation"), acceptance_criteria}],
   explicit_exclusions: list[str],
   assumptions_and_dependencies: list[str],
   client_responsibilities: list[str],
   open_questions_and_risks: list[str]
"""


def _build_acceptance_criteria(req: StructuredRequirement, cls: str) -> str:
    low = req.title.lower()
    if "category" in low and "filter" in low:
        return "Users can filter directory search results by agreed categories and sub-categories in the sidebar without SQL errors."
    if "radius" in low:
        return "Entering a valid ZIP code and 25-mile radius returns matching listings sorted by distance using the client's Google Maps Places API key."
    if "mobile homepage search" in low:
        return "On mobile viewports (<768px), the search bar is immediately visible above the fold on the homepage without opening the menu."
    if "1-column" in low:
        return "Search result cards render cleanly in 1 column on mobile viewports with zero horizontal overflow."
    if "map-split" in low:
        return "Mobile users can swipe/drag the interactive bottom map-split drawer between collapsed, half-screen, and list views."
    if "logo" in low:
        return "Updated PNG/SVG header logo renders at configured height with sticky header enabled and cache refreshed."
    if "csv" in low:
        return "All valid UTF-8 CSV vendor rows import without duplicate-key errors and appear in directory search."
    if "price-range" in low:
        return "Users can adjust min/max price-range slider controls and see filtered search counts update accurately."
    if "shopping cart" in low:
        return "Shoppers can add multiple items from different artisans to a single cart and complete checkout with accurate line-item totals."
    if "ups shipping" in low:
        return "Checkout displays live UPS shipping rates for the entered destination address before payment confirmation."
    if "stripe" in low:
        return "Stripe live/test transactions complete and failed invoice retry webhooks update member invoice status automatically."
    if "email template" in low:
        return "Welcome and invoice-paid emails render merged variables (e.g., first name) properly across major email clients."
    if "erp" in low:
        return "Split-vendor orders emit authenticated JSON webhook payloads to the agreed ERP endpoint with retry logging."
    if cls == "needs_clarification":
        return f"Pending product verification and client confirmation of exact functional criteria for '{req.title}'."
    return f"'{req.title}' passes UAT verification on staging against signed client test cases."


def _heuristic_scope(
    project_name: str,
    client_name: str,
    requirements: list[StructuredRequirement],
    findings: list[FeasibilityFinding],
    open_questions: list[str],
    target_deadline: str | None,
) -> dict:
    fmap = {f.req_id: f for f in findings}
    active_reqs = [r for r in requirements if not r.title.upper().startswith("REMOVE:")]

    deliverables: list[dict] = []
    assumptions: list[str] = [
        "Client will provide staging/admin dashboard credentials before implementation begins.",
        "Any third-party API fees (e.g., Google Maps Places API, UPS API) are billed directly to the client's vendor accounts.",
    ]
    responsibilities: list[str] = [
        "Provide timely UAT sign-off within 3 business days of staging delivery.",
        "Supply brand assets (SVG/PNG logo), external API keys, and sample data where applicable.",
    ]
    risks = list(open_questions)

    for idx, req in enumerate(active_reqs, 1):
        f = fmap.get(req.req_id)
        cls = f.classification if f else "needs_clarification"
        if cls in ("existing_configuration", "existing_with_limitation"):
            approach = "configuration"
        elif cls == "potential_custom_development":
            approach = "custom_development"
        else:
            approach = "investigation"
            risks.append(f"{req.req_id} ({req.title}) is unverified/ambiguous and requires discovery before final commitment.")

        deliverables.append(
            {
                "deliverable_id": f"DEL-{idx:03d}",
                "req_id": req.req_id,
                "title": req.title,
                "description": f"{req.description} [Feasibility: {cls}]",
                "approach": approach,
                "acceptance_criteria": _build_acceptance_criteria(req, cls),
            }
        )
        for dep in req.dependencies:
            if dep not in assumptions:
                assumptions.append(f"Dependency ({req.req_id}): {dep}")

    if target_deadline:
        assumptions.append(f"Target launch date ({target_deadline}) assumes prompt delivery of all external credentials and baseline approval.")

    exclusions = [
        "Native iOS or Android app-store mobile builds unless explicitly scoped as a separate phase.",
        "Ongoing post-launch feature additions or out-of-scope change requests without a signed change order.",
        "Content copywriting, SEO campaigns, or third-party vendor account setup.",
    ]

    return {
        "project_objective": f"Deliver {project_name} for {client_name} prioritizing built-in platform configuration before custom engineering.",
        "current_problem": f"{client_name} needs streamlined user workflows, improved capability alignment, and reliable production configuration without unnecessary custom code.",
        "proposed_solution": (
            "Configure verified built-in platform capabilities first (documented via Knowledge Brain), "
            "isolate genuinely custom widgets/middleware into clearly scoped engineering tasks, and resolve open dependencies prior to build."
        ),
        "deliverables": deliverables,
        "explicit_exclusions": exclusions,
        "assumptions_and_dependencies": assumptions,
        "client_responsibilities": responsibilities,
        "open_questions_and_risks": list(dict.fromkeys(risks)),
    }


async def build_scope_of_work(
    *,
    project_name: str,
    client_name: str,
    requirements: list[StructuredRequirement],
    findings: list[FeasibilityFinding],
    open_questions: list[str],
    target_deadline: str | None = None,
    model: str | None = None,
) -> tuple[ScopeOfWork, float, float]:
    active_reqs = [r for r in requirements if not r.title.upper().startswith("REMOVE:")]
    payload = {
        "project_name": project_name,
        "client_name": client_name,
        "target_deadline": target_deadline,
        "requirements": [r.model_dump() for r in active_reqs],
        "feasibility_findings": [f.model_dump() for f in findings],
        "open_questions": open_questions,
    }

    res = await call_claude_agent(
        system=SCOPE_SYSTEM,
        user_prompt=json.dumps(payload, indent=2),
        mock_fn=lambda: json.dumps(
            _heuristic_scope(project_name, client_name, active_reqs, findings, open_questions, target_deadline)
        ),
        model=model,
        max_tokens=1800,
    )

    try:
        m = re.search(r"\{[\s\S]*\}", res.text)
        raw = json.loads(m.group(0) if m else res.text)
    except json.JSONDecodeError:
        raw = _heuristic_scope(project_name, client_name, active_reqs, findings, open_questions, target_deadline)

    deliverables = [DeliverableItem(**d) for d in (raw.get("deliverables") or [])]
    sow = ScopeOfWork(
        project_objective=str(raw.get("project_objective", f"Deliver {project_name}")),
        current_problem=str(raw.get("current_problem", "")),
        agreed_requirements=active_reqs,
        proposed_solution=str(raw.get("proposed_solution", "")),
        deliverables=deliverables,
        explicit_exclusions=[str(x) for x in (raw.get("explicit_exclusions") or [])],
        assumptions_and_dependencies=[str(x) for x in (raw.get("assumptions_and_dependencies") or [])],
        client_responsibilities=[str(x) for x in (raw.get("client_responsibilities") or [])],
        open_questions_and_risks=[str(x) for x in (raw.get("open_questions_and_risks") or [])],
    )
    return sow, res.latency_ms, res.cost_usd
