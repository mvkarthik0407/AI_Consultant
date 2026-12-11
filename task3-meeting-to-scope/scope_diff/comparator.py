"""Scope comparison engine comparing follow-up meetings against the APPROVED baseline."""

from __future__ import annotations

import re

from app.models import ChangeItem, ChangeReport, EstimationSummary, StructuredRequirement


def _norm_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", text.lower())) - {
        "with",
        "and",
        "for",
        "the",
        "from",
        "remove",
        "custom",
    }


def _match_requirement(
    candidate: StructuredRequirement,
    baseline_reqs: list[StructuredRequirement],
) -> StructuredRequirement | None:
    cand_clean = candidate.title.replace("REMOVE:", "").strip()
    cand_toks = _norm_tokens(cand_clean)
    best: tuple[float, StructuredRequirement | None] = (0.0, None)

    for b in baseline_reqs:
        b_toks = _norm_tokens(b.title)
        if not cand_toks or not b_toks:
            continue
        overlap = len(cand_toks & b_toks) / len(cand_toks | b_toks)
        # Special handling for mobile layout evolution (1-column -> map-split drawer)
        if "mobile" in cand_clean.lower() and "mobile" in b.title.lower() and (
            ("layout" in b.title.lower() or "1-column" in b.title.lower())
            and ("map-split" in cand_clean.lower() or "drawer" in cand_clean.lower())
        ):
            overlap = max(overlap, 0.55)
        if overlap >= 0.45 and overlap > best[0]:
            best = (overlap, b)
    return best[1]


def merge_and_diff_against_baseline(
    *,
    baseline_version: int,
    new_version: int,
    baseline_reqs: list[StructuredRequirement],
    baseline_estimates: EstimationSummary,
    baseline_deadline: str | None,
    followup_reqs: list[StructuredRequirement],
    followup_deadline: str | None,
) -> tuple[list[StructuredRequirement], list[ChangeItem], dict]:
    """Compare follow-up meeting requirements against the APPROVED baseline.

    Returns (merged_active_requirements, change_items, meta_summary).
    """
    changes: list[ChangeItem] = []
    merged_map: dict[str, StructuredRequirement] = {r.req_id: r for r in baseline_reqs}
    next_num = len(baseline_reqs) + 1

    # Detect removals, modifications, additions, and out-of-scope requests
    for f_req in followup_reqs:
        is_remove = f_req.title.upper().startswith("REMOVE:")
        matched = _match_requirement(f_req, baseline_reqs)

        if is_remove:
            if matched and matched.req_id in merged_map:
                removed = merged_map.pop(matched.req_id)
                changes.append(
                    ChangeItem(
                        change_type="removed",
                        req_id=removed.req_id,
                        title=removed.title,
                        description="Removed per client request in follow-up meeting.",
                        impact_note="Reduces Phase 1 scope and estimated engineering hours.",
                        requires_extra_quote=False,
                    )
                )
            continue

        if matched:
            # Check whether requirement materially changed (e.g., 1-column toggle -> custom map-split drawer)
            if f_req.title.lower() != matched.title.lower() or (
                "map-split" in f_req.title.lower() and "map-split" not in matched.title.lower()
            ):
                updated_req = matched.model_copy(
                    update={
                        "title": f_req.title,
                        "description": f_req.description,
                        "source_quote": f_req.source_quote,
                        "timestamp": f_req.timestamp,
                        "existing_solution": "to_be_checked",
                        "estimate_status": "needs_review",
                    }
                )
                merged_map[matched.req_id] = updated_req
                changes.append(
                    ChangeItem(
                        change_type="modified",
                        req_id=matched.req_id,
                        title=f_req.title,
                        description=f"Modified from baseline '{matched.title}' to '{f_req.title}'.",
                        impact_note="Potentially expands effort from configuration to custom UI work; requires revised estimate.",
                        requires_extra_quote=True,
                    )
                )
        else:
            new_id = f"REQ-{next_num:03d}"
            next_num += 1
            added_req = f_req.model_copy(update={"req_id": new_id, "estimate_status": "needs_review"})
            merged_map[new_id] = added_req
            changes.append(
                ChangeItem(
                    change_type="out_of_scope",
                    req_id=new_id,
                    title=added_req.title,
                    description=f"New requirement introduced after baseline approval: {added_req.description[:180]}",
                    impact_note="Outside approved Phase 1 baseline — flagged for extra quotation and approval.",
                    requires_extra_quote=True,
                )
            )

    if followup_deadline and baseline_deadline and followup_deadline.lower() != baseline_deadline.lower():
        changes.append(
            ChangeItem(
                change_type="timeline_changed",
                req_id="TIMELINE",
                title=f"Target delivery shifted ({baseline_deadline} -> {followup_deadline})",
                description=f"Client requested moving launch date from {baseline_deadline} to {followup_deadline}.",
                impact_note="Compresses schedule while adding net scope; requires delivery risk & staffing review.",
                requires_extra_quote=False,
            )
        )

    merged_list = list(merged_map.values())
    return merged_list, changes, {
        "baseline_low": baseline_estimates.total_low_hours,
        "baseline_likely": baseline_estimates.total_likely_hours,
        "baseline_high": baseline_estimates.total_high_hours,
    }


def finalize_change_report(
    *,
    baseline_version: int,
    new_version: int,
    changes: list[ChangeItem],
    baseline_hours: dict,
    new_estimates: EstimationSummary,
) -> ChangeReport:
    d_low = round(new_estimates.total_low_hours - baseline_hours["baseline_low"], 1)
    d_likely = round(new_estimates.total_likely_hours - baseline_hours["baseline_likely"], 1)
    d_high = round(new_estimates.total_high_hours - baseline_hours["baseline_high"], 1)

    extra_count = sum(1 for c in changes if c.requires_extra_quote)
    summary = (
        f"Detected {len(changes)} change(s) compared against approved baseline v{baseline_version}: "
        f"{extra_count} item(s) flagged as out-of-scope / requiring additional quotation."
    )
    return ChangeReport(
        baseline_version=baseline_version,
        new_version=new_version,
        changes=changes,
        hour_delta_low=d_low,
        hour_delta_likely=d_likely,
        hour_delta_high=d_high,
        summary=summary,
    )
