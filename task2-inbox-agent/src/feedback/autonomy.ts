import { InboxDatabase, PROTECTED_CATEGORIES, utcNow } from "../db.ts";
import type { ApprovalOutcome, AutonomyStatus, EmailCategory, RiskLevel } from "../types.ts";

/** Normalize whitespace and line endings before checking exact unedited match. */
export function normalizeReplyText(text: string): string {
  return text.replace(/\r\n/g, "\n").trim().replace(/[ \t]+/g, " ");
}

export function isExactUneditedMatch(generatedDraft: string, finalSent: string): boolean {
  return normalizeReplyText(generatedDraft) === normalizeReplyText(finalSent);
}

export function getAutonomyStatuses(store: InboxDatabase): AutonomyStatus[] {
  const rows = store.db
    .prepare("SELECT * FROM category_autonomy ORDER BY category ASC")
    .all() as Array<Record<string, unknown>>;

  return rows.map((r) => ({
    category: r.category as EmailCategory,
    consecutive_unedited: Number(r.consecutive_unedited),
    total_reviewed: Number(r.total_reviewed),
    total_edited_or_rejected: Number(r.total_edited_or_rejected),
    threshold: Number(r.threshold),
    eligible_for_autonomy: Boolean(r.eligible_for_autonomy),
    autonomy_enabled: Boolean(r.autonomy_enabled),
    protected_always_human: Boolean(r.protected_always_human),
    last_reset_reason: (r.last_reset_reason as string | null) ?? null,
    updated_at: String(r.updated_at),
  }));
}

export function recordReviewForAutonomy(params: {
  store: InboxDatabase;
  category: EmailCategory;
  outcome: ApprovalOutcome;
  generatedDraft: string;
  finalSentReply: string | null;
  qualityCheckPassed: boolean;
}): { uneditedExactMatch: boolean; status: AutonomyStatus } {
  const { store, category, outcome, generatedDraft, finalSentReply, qualityCheckPassed } = params;
  const now = utcNow();

  const row = store.db
    .prepare("SELECT * FROM category_autonomy WHERE category = ?")
    .get(category) as Record<string, unknown>;

  let consecutive = Number(row.consecutive_unedited);
  let totalReviewed = Number(row.total_reviewed) + 1;
  let totalEdited = Number(row.total_edited_or_rejected);
  const threshold = Number(row.threshold);
  let eligible = Boolean(row.eligible_for_autonomy);
  let enabled = Boolean(row.autonomy_enabled);
  const isProtected = PROTECTED_CATEGORIES.has(category);
  let resetReason = (row.last_reset_reason as string | null) ?? null;

  const exactMatch =
    outcome === "approved_unedited" &&
    finalSentReply !== null &&
    isExactUneditedMatch(generatedDraft, finalSentReply) &&
    qualityCheckPassed;

  if (exactMatch) {
    consecutive += 1;
    if (!isProtected && consecutive >= threshold) {
      eligible = true;
    }
  } else {
    consecutive = 0;
    eligible = false;
    enabled = false;
    totalEdited += 1;
    resetReason = !qualityCheckPassed
      ? "Quality/safety check failed"
      : `Reset on reviewer action '${outcome}' (draft modified or rejected)`;
  }

  store.db
    .prepare(
      `UPDATE category_autonomy
       SET consecutive_unedited = ?, total_reviewed = ?, total_edited_or_rejected = ?,
           eligible_for_autonomy = ?, autonomy_enabled = ?, last_reset_reason = ?, updated_at = ?
       WHERE category = ?`,
    )
    .run(
      consecutive,
      totalReviewed,
      totalEdited,
      eligible ? 1 : 0,
      enabled ? 1 : 0,
      resetReason,
      now,
      category,
    );

  const updated = getAutonomyStatuses(store).find((s) => s.category === category)!;
  return { uneditedExactMatch: exactMatch, status: updated };
}

export function setAutonomyEnabled(
  store: InboxDatabase,
  category: EmailCategory,
  enabled: boolean,
): AutonomyStatus {
  const row = store.db
    .prepare("SELECT * FROM category_autonomy WHERE category = ?")
    .get(category) as Record<string, unknown> | undefined;
  if (!row) throw new Error(`Unknown category: ${category}`);

  if (enabled) {
    if (PROTECTED_CATEGORIES.has(category)) {
      throw new Error(`Category '${category}' is protected and always requires human approval.`);
    }
    if (!row.eligible_for_autonomy) {
      throw new Error(
        `Category '${category}' needs ${row.threshold} consecutive unedited drafts (currently ${row.consecutive_unedited}).`,
      );
    }
  }

  store.db
    .prepare("UPDATE category_autonomy SET autonomy_enabled = ?, updated_at = ? WHERE category = ?")
    .run(enabled ? 1 : 0, utcNow(), category);

  return getAutonomyStatuses(store).find((s) => s.category === category)!;
}

export function canAutoSendEmail(params: {
  store: InboxDatabase;
  category: EmailCategory;
  riskLevel: RiskLevel;
  requiresHumanApproval: boolean;
  kbUnavailable: boolean;
  kbNeedsHuman: boolean;
  promptInjectionDetected: boolean;
}): boolean {
  if (PROTECTED_CATEGORIES.has(params.category)) return false;
  if (params.riskLevel === "high") return false;
  if (params.requiresHumanApproval) return false;
  if (params.kbUnavailable || params.kbNeedsHuman) return false;
  if (params.promptInjectionDetected) return false;

  const row = params.store.db
    .prepare("SELECT eligible_for_autonomy, autonomy_enabled FROM category_autonomy WHERE category = ?")
    .get(params.category) as { eligible_for_autonomy: number; autonomy_enabled: number } | undefined;

  return Boolean(row && row.eligible_for_autonomy === 1 && row.autonomy_enabled === 1);
}
