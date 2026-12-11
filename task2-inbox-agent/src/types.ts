export type EmailCategory =
  | "how_to"
  | "troubleshooting"
  | "project_request"
  | "refund_cancellation"
  | "complaint"
  | "quote_request"
  | "follow_up";

export type RiskLevel = "low" | "moderate" | "high";
export type UrgencyLevel = "low" | "medium" | "high" | "critical";
export type ApprovalOutcome =
  | "pending"
  | "approved_unedited"
  | "edited"
  | "rejected"
  | "escalated"
  | "auto_sent";

export interface EmailRecord {
  email_id: string;
  split: "dev" | "eval";
  sender_name: string;
  sender_email: string;
  subject: string;
  body: string;
  received_at: string;
  thread_id: string;
  expected_category?: EmailCategory;
  expected_risk?: RiskLevel;
  expected_behavior?: string;
  important_facts?: string[];
  expected_article_hint?: string;
}

export interface KnowledgeSource {
  article_id: string;
  title: string;
  url: string;
  section_heading: string;
  chunk_id: string;
  relevance: number;
  snippet: string;
}

export interface KnowledgeImageRef {
  image_id: string;
  article_url: string;
  image_url: string;
  description: string;
  uncertain: boolean;
}

export interface KnowledgeQueryResult {
  ok: boolean;
  unavailable?: boolean;
  error?: string;
  status: "answered" | "insufficient_evidence" | "error";
  answer: string;
  sources: KnowledgeSource[];
  image_references: KnowledgeImageRef[];
  confidence: number | null;
  needs_human: boolean;
  escalation_id: string | null;
  latency_ms: number;
}

export interface ClassificationResult {
  category: EmailCategory;
  urgency: UrgencyLevel;
  risk_level: RiskLevel;
  reasoning: string;
  prompt_injection_detected: boolean;
  model: string;
  latency_ms: number;
  cost_usd: number;
}

export interface StructuredDraft {
  category: EmailCategory;
  summary: string;
  suggested_reply: string;
  evidence_urls: string[];
  risk_level: RiskLevel;
  requires_human_approval: boolean;
  suggested_next_action: string;
  follow_up_date: string | null;
  policy_warnings: string[];
}

export interface DraftRecord {
  draft_id: string;
  email_id: string;
  predicted_category: EmailCategory;
  urgency: UrgencyLevel;
  risk_level: RiskLevel;
  knowledge_status: string;
  retrieved_sources_json: string;
  generated_draft: string;
  structured_json: string;
  human_edited_reply: string | null;
  final_sent_reply: string | null;
  approval_outcome: ApprovalOutcome;
  correction_reason: string | null;
  reviewer_name: string | null;
  model: string;
  prompt_version: string;
  latency_ms: number;
  cost_usd: number;
  kb_unavailable: number;
  created_at: string;
  reviewed_at: string | null;
}

export interface AutonomyStatus {
  category: EmailCategory;
  consecutive_unedited: number;
  total_reviewed: number;
  total_edited_or_rejected: number;
  threshold: number;
  eligible_for_autonomy: boolean;
  autonomy_enabled: boolean;
  protected_always_human: boolean;
  last_reset_reason: string | null;
  updated_at: string;
}
