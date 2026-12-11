"""Pydantic data contracts for Task 1: Knowledge Brain API and pipeline."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class SourceCitation(BaseModel):
    article_id: str
    title: str
    url: str
    section_heading: str = ""
    chunk_id: str = ""
    relevance: float = Field(..., ge=0.0, le=1.0)
    snippet: str = ""


class ImageReference(BaseModel):
    image_id: str
    article_url: str
    image_url: str
    local_path: str = ""
    description: str
    surrounding_text: str = ""
    uncertain: bool = False


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    top_k: int = Field(default=6, ge=1, le=20)
    retrieval_mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    include_images: bool = True
    model: Optional[str] = None
    auto_escalate: bool = True
    caller: str = "api"


class QueryResponse(BaseModel):
    request_id: str
    question: str
    answer: str
    status: Literal["answered", "insufficient_evidence", "error"]
    sources: list[SourceCitation] = Field(default_factory=list)
    image_references: list[ImageReference] = Field(default_factory=list)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    needs_human: bool
    escalation_id: Optional[str] = None
    escalation_reason: Optional[str] = None
    retrieval_mode: str = "hybrid"
    model: str
    latency_ms: float
    cost_usd: float = 0.0


class IngestionRunRequest(BaseModel):
    sitemap_url: Optional[str] = None
    max_pages: Optional[int] = Field(default=None, ge=1, le=5000)
    force_reprocess: bool = False
    process_images: bool = True
    seed_urls: Optional[list[str]] = None
    chunk_strategy: Literal["heading_aware", "fixed_window"] = "heading_aware"


class IngestionStatusResponse(BaseModel):
    job_running: bool
    current_job_id: Optional[str] = None
    total_manifest_urls: int
    completed_urls: int
    pending_urls: int
    failed_urls: int
    removed_urls: int
    active_articles: int
    total_chunks: int
    total_images: int
    last_run: Optional[dict] = None


class EscalationCreateRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    reason: str = Field(default="Insufficient product documentation evidence", max_length=500)
    evidence_summary: str = ""
    caller: str = "api"


class EscalationResolveRequest(BaseModel):
    expert_name: str = Field(..., min_length=1, max_length=120)
    answer: str = Field(..., min_length=3, max_length=5000)
    supporting_url: Optional[str] = None
    scope: Literal["global", "customer_specific"] = "global"
    approved_for_retrieval: bool = True
    expires_at: Optional[str] = None


class EscalationRecord(BaseModel):
    escalation_id: str
    question: str
    reason: str
    evidence_summary: str
    status: Literal["open", "resolved", "dismissed"]
    caller: str
    created_at: str
    resolved_at: Optional[str] = None
    expert_name: Optional[str] = None
    expert_answer: Optional[str] = None
    supporting_url: Optional[str] = None
    scope: Optional[str] = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str = "task1-knowledge-brain"
    llm_mode: str
    active_articles: int
    total_chunks: int
    total_images: int
    open_escalations: int
    embedding_backend: str
