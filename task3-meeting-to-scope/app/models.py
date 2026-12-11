"""Pydantic models for Task 3: Meeting to Scope of Work."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class StructuredRequirement(BaseModel):
    req_id: str
    title: str
    description: str
    source_quote: str
    speaker: str = ""
    timestamp: str = ""
    status: Literal["confirmed", "unclear", "disputed"] = "confirmed"
    priority: Literal["must_have", "should_have", "optional"] = "must_have"
    inferred_by_agent: bool = False
    existing_solution: str = "to_be_checked"
    acceptance_criteria: str = ""
    dependencies: list[str] = Field(default_factory=list)
    estimate_status: Literal["not_estimated", "estimated", "needs_review"] = "not_estimated"


class FeasibilityFinding(BaseModel):
    req_id: str
    classification: Literal[
        "existing_configuration",
        "existing_with_limitation",
        "potential_custom_development",
        "needs_clarification",
    ]
    summary: str
    evidence_urls: list[str] = Field(default_factory=list)
    kb_status: str = "answered"
    notes: str = ""


class DeliverableItem(BaseModel):
    deliverable_id: str
    req_id: str
    title: str
    description: str
    approach: Literal["configuration", "custom_development", "investigation"]
    acceptance_criteria: str


class ScopeOfWork(BaseModel):
    project_objective: str
    current_problem: str
    agreed_requirements: list[StructuredRequirement]
    proposed_solution: str
    deliverables: list[DeliverableItem]
    explicit_exclusions: list[str]
    assumptions_and_dependencies: list[str]
    client_responsibilities: list[str]
    open_questions_and_risks: list[str]


class TaskEstimate(BaseModel):
    task_id: str
    req_id: str
    task_name: str
    category: Literal["clarification", "configuration", "backend", "frontend", "integration", "testing", "deployment"]
    low_hours: float
    likely_hours: float
    high_hours: float
    reasoning: str
    assumptions: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    uncertainty: Literal["low", "medium", "high"] = "medium"


class EstimationSummary(BaseModel):
    tasks: list[TaskEstimate]
    total_low_hours: float
    total_likely_hours: float
    total_high_hours: float
    hourly_rate: float
    currency: str
    tax_rate: float
    estimated_cost_low: float
    estimated_cost_likely: float
    estimated_cost_high: float
    pricing_note: str


class ChangeItem(BaseModel):
    change_type: Literal["added", "modified", "removed", "out_of_scope", "timeline_changed"]
    req_id: str
    title: str
    description: str
    impact_note: str
    requires_extra_quote: bool = False


class ChangeReport(BaseModel):
    baseline_version: int
    new_version: int
    changes: list[ChangeItem]
    hour_delta_low: float
    hour_delta_likely: float
    hour_delta_high: float
    summary: str


class ProcessTranscriptRequest(BaseModel):
    project_name: str = Field(..., min_length=2, max_length=200)
    client_name: str = Field(..., min_length=2, max_length=150)
    meeting_title: str = "Initial Discovery Meeting"
    meeting_date: str = "2026-10-20"
    transcript_text: str = Field(..., min_length=20)
    target_deadline: Optional[str] = None
    hourly_rate: Optional[float] = None
    model: Optional[str] = None


class FollowupTranscriptRequest(BaseModel):
    meeting_title: str = "Follow-up Scope Review"
    meeting_date: str = "2026-10-24"
    transcript_text: str = Field(..., min_length=20)
    target_deadline: Optional[str] = None
    model: Optional[str] = None


class ApproveVersionRequest(BaseModel):
    version: Optional[int] = None
    reviewer_name: str = Field(..., min_length=2, max_length=120)
    notes: str = ""
