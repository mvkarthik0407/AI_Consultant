import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { TASK2_ROOT } from "../config.ts";
import { InboxDatabase, utcNow } from "../db.ts";
import { generateEmailDraft } from "../drafting/drafter.ts";
import { getActivePrompt } from "../drafting/prompts.ts";
import { canAutoSendEmail, recordReviewForAutonomy } from "../feedback/autonomy.ts";
import { maskEmail, sha256 } from "../feedback/store.ts";
import { KnowledgeBrainClient } from "../knowledge-client/client.ts";
import type { DraftRecord, EmailRecord } from "../types.ts";
import { classifyEmail } from "./classifier.ts";

export function loadSeedEmails(store: InboxDatabase, datasetPath?: string): number {
  const filePath = datasetPath ?? path.join(TASK2_ROOT, "data", "emails_50.json");
  const raw = fs.readFileSync(filePath, "utf-8");
  const emails = JSON.parse(raw) as EmailRecord[];

  const stmt = store.db.prepare(`
    INSERT OR IGNORE INTO emails(
      email_id, split, sender_name, sender_email, subject, body, received_at, thread_id,
      expected_category, expected_risk, expected_behavior, important_facts_json, expected_article_hint
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
  `);

  for (const e of emails) {
    stmt.run(
      e.email_id,
      e.split ?? "dev",
      e.sender_name,
      e.sender_email,
      e.subject,
      e.body,
      e.received_at,
      e.thread_id,
      e.expected_category ?? null,
      e.expected_risk ?? null,
      e.expected_behavior ?? null,
      JSON.stringify(e.important_facts ?? []),
      e.expected_article_hint ?? "",
    );
  }
  return emails.length;
}

export async function processEmail(params: {
  store: InboxDatabase;
  kbClient: KnowledgeBrainClient;
  email: EmailRecord;
  model?: string;
}): Promise<{
  draft: DraftRecord;
  autoSent: boolean;
  kbUnavailable: boolean;
}> {
  const { store, kbClient, email, model } = params;
  const now = utcNow();
  const promptVer = getActivePrompt(store);

  // 1. Classify email intent, urgency, and risk
  const cls = await classifyEmail(email, model);

  // 2. Query Task 1 Knowledge Brain over HTTP API (never duplicating Task 1 internals)
  const kbQueryText = `${email.subject}. ${email.body.slice(0, 600)}`;
  const kb = await kbClient.query(kbQueryText, 5);

  // 3. Generate structured grounded draft
  const draftRes = await generateEmailDraft({
    email,
    classification: cls,
    knowledge: kb,
    promptVersion: promptVer,
    model,
  });

  // 4. Evaluate whether 20-consecutive-approval autonomy rule permits simulated auto-send
  const autoSendEligible = canAutoSendEmail({
    store,
    category: cls.category,
    riskLevel: draftRes.draft.risk_level,
    requiresHumanApproval: draftRes.draft.requires_human_approval,
    kbUnavailable: Boolean(kb.unavailable),
    kbNeedsHuman: kb.needs_human,
    promptInjectionDetected: cls.prompt_injection_detected,
  });

  const draftId = `drf_${crypto.randomUUID().slice(0, 12)}`;
  const totalLatency = Number((cls.latency_ms + kb.latency_ms + draftRes.latencyMs).toFixed(2));
  const totalCost = Number((cls.cost_usd + draftRes.costUsd).toFixed(6));
  const outcome = autoSendEligible ? "auto_sent" : "pending";
  const finalSent = autoSendEligible ? draftRes.draft.suggested_reply : null;

  store.db
    .prepare(
      `INSERT INTO email_drafts(
        draft_id, email_id, predicted_category, urgency, risk_level,
        knowledge_status, retrieved_sources_json, generated_draft, structured_json,
        final_sent_reply, approval_outcome, model, prompt_version,
        latency_ms, cost_usd, kb_unavailable, created_at, reviewed_at
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    )
    .run(
      draftId,
      email.email_id,
      cls.category,
      cls.urgency,
      draftRes.draft.risk_level,
      kb.unavailable ? "unavailable" : kb.status,
      JSON.stringify(kb.sources),
      draftRes.draft.suggested_reply,
      JSON.stringify(draftRes.draft),
      finalSent,
      outcome,
      draftRes.model,
      promptVer.version,
      totalLatency,
      totalCost,
      kb.unavailable ? 1 : 0,
      now,
      autoSendEligible ? now : null,
    );

  if (autoSendEligible && finalSent) {
    store.db
      .prepare(
        `INSERT OR IGNORE INTO sent_audit_log(
          idempotency_key, draft_id, email_id, recipient_masked, delivery_mode, sent_text_hash, sent_at
        ) VALUES (?, ?, ?, ?, 'auto_simulated', ?, ?)`,
      )
      .run(`auto_${draftId}`, draftId, email.email_id, maskEmail(email.sender_email), sha256(finalSent), now);

    recordReviewForAutonomy({
      store,
      category: cls.category,
      outcome: "approved_unedited",
      generatedDraft: draftRes.draft.suggested_reply,
      finalSentReply: finalSent,
      qualityCheckPassed: true,
    });
  }

  const saved = store.db
    .prepare("SELECT * FROM email_drafts WHERE draft_id = ?")
    .get(draftId) as unknown as DraftRecord;

  return {
    draft: saved,
    autoSent: autoSendEligible,
    kbUnavailable: Boolean(kb.unavailable),
  };
}
