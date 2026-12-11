"""Agent 5: Proposal & Consistency Review Agent combining scope and estimates for human approval."""

from __future__ import annotations

from app.llm import call_claude_agent
from app.models import ChangeReport, EstimationSummary, FeasibilityFinding, ScopeOfWork


PROPOSAL_SYSTEM = """You are the Proposal and Review Agent.
Draft a clear, commercial, client-ready proposal in Markdown combining the approved/pending Scope of Work and Estimation Summary.
CONSISTENCY RULES:
1. Never guarantee any requirement whose feasibility is 'needs_clarification' — explicitly label it as subject to discovery.
2. Include all sections: Executive Summary, Client Problem & Proposed Solution, Scope & Deliverables, Timeline & Milestones, Estimated Effort & Pricing Assumptions, Client Responsibilities, Exclusions & Dependencies, Risks & Open Questions, Approval & Next Steps.
3. Mark the document header as PENDING HUMAN REVIEW until approved."""


def _render_deterministic_proposal(
    *,
    project_name: str,
    client_name: str,
    version: int,
    scope: ScopeOfWork,
    estimates: EstimationSummary,
    findings: list[FeasibilityFinding],
    target_deadline: str | None,
    change_report: ChangeReport | None = None,
) -> str:
    fmap = {f.req_id: f for f in findings}
    unverified = [f.req_id for f in findings if f.classification == "needs_clarification"]

    lines: list[str] = [
        f"# Proposal: {project_name} (v{version})",
        f"**Client:** {client_name}  ",
        f"**Status:** PENDING HUMAN APPROVAL (Do not send to client until reviewed)  ",
        f"**Target Milestone:** {target_deadline or 'To be confirmed after discovery'}",
        "",
        "## 1. Executive Summary",
        scope.project_objective,
        "",
    ]

    if change_report:
        lines.extend(
            [
                f"## Change Summary vs. Approved Baseline (v{change_report.baseline_version} -> v{change_report.new_version})",
                change_report.summary,
                f"- **Hour Delta:** {change_report.hour_delta_low:+.1f}h (low) / {change_report.hour_delta_likely:+.1f}h (likely) / {change_report.hour_delta_high:+.1f}h (high)",
                "",
            ]
        )
        for ch in change_report.changes:
            tag = "OUT OF SCOPE — EXTRA QUOTE" if ch.requires_extra_quote else ch.change_type.upper()
            lines.append(f"- **[{tag}] {ch.title} ({ch.req_id}):** {ch.description} _{ch.impact_note}_")
        lines.append("")

    lines.extend(
        [
            "## 2. Client Problem & Proposed Solution",
            f"**Problem:** {scope.current_problem}",
            "",
            f"**Proposed Solution:** {scope.proposed_solution}",
            "",
            "## 3. Scope & Deliverables",
        ]
    )

    for d in scope.deliverables:
        f = fmap.get(d.req_id)
        cls_badge = f.classification if f else "needs_clarification"
        caution = " *(Subject to verification — not guaranteed until clarified)*" if cls_badge == "needs_clarification" else ""
        lines.extend(
            [
                f"### {d.deliverable_id}: {d.title}{caution}",
                f"- **Approach:** `{d.approach}` (`{cls_badge}`)",
                f"- **Details:** {d.description}",
                f"- **Acceptance Criteria:** {d.acceptance_criteria}",
                "",
            ]
        )

    lines.extend(
        [
            "## 4. Timeline & Milestones",
            f"- **Milestone 1 — Discovery & Baseline Sign-Off:** Resolve {len(scope.open_questions_and_risks)} open question(s) and supply external API keys.",
            f"- **Milestone 2 — Configuration & Custom Engineering:** Execute {len(estimates.tasks)} scoped tasks.",
            f"- **Milestone 3 — Staging UAT & Launch:** Target {target_deadline or 'TBD upon Milestone 1 sign-off'}.",
            "",
            "## 5. Estimated Effort & Pricing Assumptions",
            "| Task ID | Task | Category | Low | Likely | High | Uncertainty |",
            "|---|---|---|---|---|---|---|",
        ]
    )

    for t in estimates.tasks:
        lines.append(
            f"| {t.task_id} | {t.task_name} | {t.category} | {t.low_hours:.1f}h | {t.likely_hours:.1f}h | {t.high_hours:.1f}h | {t.uncertainty} |"
        )

    lines.extend(
        [
            "",
            f"**Total Hours:** {estimates.total_low_hours:.1f}h (Low) / **{estimates.total_likely_hours:.1f}h (Likely)** / {estimates.total_high_hours:.1f}h (High)  ",
            f"**Estimated Investment ({estimates.currency} @ {estimates.hourly_rate:.2f}/hr):** "
            f"{estimates.currency} {estimates.estimated_cost_low:,.2f} – {estimates.estimated_cost_high:,.2f} "
            f"(Likely: **{estimates.currency} {estimates.estimated_cost_likely:,.2f}**)  ",
            f"_{estimates.pricing_note}_",
            "",
            "## 6. Client Responsibilities",
            *[f"- {c}" for c in scope.client_responsibilities],
            "",
            "## 7. Explicit Exclusions & Dependencies",
            "**Exclusions:**",
            *[f"- {e}" for e in scope.explicit_exclusions],
            "",
            "**Assumptions & Dependencies:**",
            *[f"- {a}" for a in scope.assumptions_and_dependencies],
            "",
            "## 8. Risks & Open Questions",
            *(
                [f"- {q}" for q in scope.open_questions_and_risks]
                if scope.open_questions_and_risks
                else ["- No unresolved questions flagged."]
            ),
            "",
            "## 9. Approval & Next Steps",
            f"- Unverified items requiring clarification before commitment: {', '.join(unverified) if unverified else 'None'}",
            "- Next step: Internal human reviewer approves this version before sharing with the client.",
        ]
    )
    return "\n".join(lines)


async def draft_proposal(
    *,
    project_name: str,
    client_name: str,
    version: int,
    scope: ScopeOfWork,
    estimates: EstimationSummary,
    findings: list[FeasibilityFinding],
    target_deadline: str | None = None,
    change_report: ChangeReport | None = None,
    model: str | None = None,
) -> tuple[str, float, float]:
    deterministic_md = _render_deterministic_proposal(
        project_name=project_name,
        client_name=client_name,
        version=version,
        scope=scope,
        estimates=estimates,
        findings=findings,
        target_deadline=target_deadline,
        change_report=change_report,
    )

    res = await call_claude_agent(
        system=PROPOSAL_SYSTEM,
        user_prompt=f"Polish and verify consistency of this proposal without removing any numbers, IDs, exclusions, or caveats:\n\n{deterministic_md}",
        mock_fn=lambda: deterministic_md,
        model=model,
        max_tokens=2400,
    )
    return res.text, res.latency_ms, res.cost_usd
