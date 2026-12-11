import crypto from "node:crypto";
import { InboxDatabase, utcNow } from "../db.ts";
import { isExactUneditedMatch, recordReviewForAutonomy } from "./autonomy.ts";
import type { ApprovalOutcome, AutonomyStatus, DraftRecord, EmailCategory } from "../types.ts";

export function maskEmail(email: string): string {
  const parts = email.split("@");
  if (parts.length !== 2) return "***";
  const [local, domain] = parts;
  return `${local.slice(0, 1)}***@${domain}`;
}

export function sha256(text: string): string {
  return crypto.createHash("sha256").update(text, "utf8").digest("hex");
}

export interface ReviewInput {
  draftId: string;
  action: "approve" | "edit" | "reject" | "escalate";
  finalReply?: string;
  correctionReason?: string;
  reviewerName?: string;
  idempotencyKey?: string;
}

export interface ReviewResult {
  draft: DraftRecord;
  autonomy: AutonomyStatus;
  duplicatePrevented: boolean;
  sentAuditId: string | null;
}

export function submitHumanReview(store: InboxDatabase, input: ReviewInput): ReviewResult {
  const now = utcNow();
  const draft = store.db
    .prepare("SELECT * FROM email_drafts WHERE draft_id = ?")
    .get(input.draftId) as unknown as DraftRecord | undefined;
  if (!draft) {
    throw new Error(`Draft ${input.draftId} not found`);
  }

  const emailRow = store.db
    .prepare("SELECT sender_email FROM emails WHERE email_id = ?")
    .get(draft.email_id) as { sender_email: string };

  const idempotencyKey = input.idempotencyKey ?? `rev_${input.draftId}_${input.action}`;
  const existingSend = store.db
    .prepare("SELECT * FROM sent_audit_log WHERE idempotency_key = ?")
    .get(idempotencyKey) as { idempotency_key: string } | undefined;

  if (existingSend && (input.action === "approve" || input.action === "edit" || input.action === "reject")) {
    const autonomy = store.db
      .prepare("SELECT * FROM category_autonomy WHERE category = ?")
      .get(draft.predicted_category) as unknown as AutonomyStatus;
    return {
      draft,
      autonomy,
      duplicatePrevented: true,
      sentAuditId: existingSend.idempotency_key,
    };
  }

  const reviewer = input.reviewerName?.trim() || "Support Reviewer";
  let outcome: ApprovalOutcome = "pending";
  let humanEditedReply: string | null = null;
  let finalSentReply: string | null = null;
  let qualityPassed = true;

  if (input.action === "approve") {
    const candidate = input.finalReply?.trim() || draft.generated_draft;
    if (isExactUneditedMatch(draft.generated_draft, candidate)) {
      outcome = "approved_unedited";
      finalSentReply = draft.generated_draft;
    } else {
      // Reviewer modified text even while clicking approve — must be treated as edited!
      outcome = "edited";
      humanEditedReply = candidate;
      finalSentReply = candidate;
    }
  } else if (input.action === "edit") {
    const edited = input.finalReply?.trim();
    if (!edited) throw new Error("Edited reply text cannot be empty");
    outcome = isExactUneditedMatch(draft.generated_draft, edited) ? "approved_unedited" : "edited";
    humanEditedReply = outcome === "edited" ? edited : null;
    finalSentReply = edited;
  } else if (input.action === "reject") {
    const replacement = input.finalReply?.trim();
    if (!replacement) throw new Error("Replacement reply required when rejecting draft");
    outcome = "rejected";
    humanEditedReply = replacement;
    finalSentReply = replacement;
    qualityPassed = false;
  } else if (input.action === "escalate") {
    outcome = "escalated";
    qualityPassed = false;
  }

  store.db
    .prepare(
      `UPDATE email_drafts
       SET human_edited_reply = ?, final_sent_reply = ?, approval_outcome = ?,
           correction_reason = ?, reviewer_name = ?, reviewed_at = ?
       WHERE draft_id = ?`,
    )
    .run(
      humanEditedReply,
      finalSentReply,
      outcome,
      input.correctionReason ?? null,
      reviewer,
      now,
      draft.draft_id,
    );

  const feedbackId = `fb_${crypto.randomUUID().slice(0, 12)}`;
  const { uneditedExactMatch, status: autonomyStatus } = recordReviewForAutonomy({
    store,
    category: draft.predicted_category as EmailCategory,
    outcome,
    generatedDraft: draft.generated_draft,
    finalSentReply,
    qualityCheckPassed: qualityPassed,
  });

  store.db
    .prepare(
      `INSERT INTO review_feedback(
        feedback_id, draft_id, email_id, category, outcome, unedited_exact_match,
        correction_reason, prompt_version, reviewer_name, created_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    )
    .run(
      feedbackId,
      draft.draft_id,
      draft.email_id,
      draft.predicted_category,
      outcome,
      uneditedExactMatch ? 1 : 0,
      input.correctionReason ?? "",
      draft.prompt_version,
      reviewer,
      now,
    );

  let sentAuditId: string | null = null;
  if (finalSentReply && outcome !== "escalated") {
    store.db
      .prepare(
        `INSERT OR IGNORE INTO sent_audit_log(
          idempotency_key, draft_id, email_id, recipient_masked, delivery_mode, sent_text_hash, sent_at
        ) VALUES (?, ?, ?, ?, 'simulated', ?, ?)`,
      )
      .run(
        idempotencyKey,
        draft.draft_id,
        draft.email_id,
        maskEmail(emailRow.sender_email),
        sha256(finalSentReply),
        now,
      );
    sentAuditId = idempotencyKey;
  }

  const updatedDraft = store.db
    .prepare("SELECT * FROM email_drafts WHERE draft_id = ?")
    .get(draft.draft_id) as unknown as DraftRecord;

  return {
    draft: updatedDraft,
    autonomy: autonomyStatus,
    duplicatePrevented: false,
    sentAuditId,
  };
}
