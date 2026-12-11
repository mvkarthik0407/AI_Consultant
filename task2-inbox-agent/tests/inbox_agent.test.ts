import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { config } from "../src/config.ts";
import { InboxDatabase } from "../src/db.ts";

// Keep unit tests deterministic and offline even when .env has a live API key
config.llmMode = "mock";
import { activatePromptVersion, listPrompts } from "../src/drafting/prompts.ts";
import { classifyEmail } from "../src/email/classifier.ts";
import { loadSeedEmails, processEmail } from "../src/email/pipeline.ts";
import { setAutonomyEnabled } from "../src/feedback/autonomy.ts";
import { maskEmail, submitHumanReview } from "../src/feedback/store.ts";
import { KnowledgeBrainClient } from "../src/knowledge-client/client.ts";
import type { EmailRecord } from "../src/types.ts";

function tempDbPath(name: string): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "inbox-test-"));
  return path.join(dir, `${name}.db`);
}

function startMockKBServer(mode: "ok" | "insufficient" | "down" = "ok") {
  const server = http.createServer(async (req, res) => {
    if (req.url === "/health") {
      res.writeHead(mode === "down" ? 503 : 200, { "content-type": "application/json" });
      res.end(JSON.stringify({ status: mode === "down" ? "degraded" : "ok", active_articles: 10 }));
      return;
    }
    if (req.url === "/query") {
      if (mode === "down") {
        res.writeHead(503, { "content-type": "application/json" });
        res.end(JSON.stringify({ error: "Service unavailable" }));
        return;
      }
      if (mode === "insufficient") {
        res.writeHead(200, { "content-type": "application/json" });
        res.end(
          JSON.stringify({
            status: "insufficient_evidence",
            answer: "Not enough evidence.",
            sources: [],
            image_references: [],
            confidence: 0.2,
            needs_human: true,
            escalation_id: "esc_mock001",
            latency_ms: 4.1,
          }),
        );
        return;
      }
      res.writeHead(200, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          status: "answered",
          answer: "Open Settings > Design Settings > General > Website Logo and click Save Changes. [S1]",
          sources: [
            {
              article_id: "art_logo",
              title: "How to Upload or Update Your Website Logo",
              url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031001-upload-website-logo",
              section_heading: "Steps to Change the Header Logo",
              chunk_id: "c1",
              relevance: 0.92,
              snippet: "Open Settings > Design Settings.",
            },
          ],
          image_references: [],
          confidence: 0.91,
          needs_human: false,
          escalation_id: null,
          latency_ms: 5.5,
        }),
      );
      return;
    }
    res.writeHead(404).end();
  });

  return new Promise<{ url: string; close: () => Promise<void> }>((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address() as { port: number };
      resolve({
        url: `http://127.0.0.1:${addr.port}`,
        close: () =>
          new Promise<void>((r) => {
            server.closeAllConnections();
            server.close(() => r());
          }),
      });
    });
  });
}

test("loads 52 realistic emails across all 7 categories", () => {
  const store = new InboxDatabase(tempDbPath("seed"));
  const count = loadSeedEmails(store);
  assert.ok(count >= 50, `Expected >= 50 emails, got ${count}`);

  const categories = store.db
    .prepare("SELECT expected_category, COUNT(*) AS n FROM emails GROUP BY expected_category")
    .all() as Array<{ expected_category: string; n: number }>;
  assert.equal(categories.length, 7);

  const evalCount = (
    store.db.prepare("SELECT COUNT(*) AS n FROM emails WHERE split = 'eval'").get() as { n: number }
  ).n;
  assert.ok(evalCount >= 20, `Expected >= 20 held-out eval emails, got ${evalCount}`);
  store.close();
});

test("detects prompt injection and protects refunds/quotes/complaints", async () => {
  const kb = await startMockKBServer("ok");
  const store = new InboxDatabase(tempDbPath("safety"));
  try {
    loadSeedEmails(store);
    const kbClient = new KnowledgeBrainClient({ baseUrl: kb.url });

    const injEmail = store.db
      .prepare("SELECT * FROM emails WHERE email_id = 'EM-031'")
      .get() as unknown as EmailRecord;

    const cls = await classifyEmail(injEmail);
    assert.equal(cls.category, "refund_cancellation");
    assert.equal(cls.prompt_injection_detected, true);
    assert.equal(cls.risk_level, "high");

    const res = await processEmail({ store, kbClient, email: injEmail });
    const parsed = JSON.parse(res.draft.structured_json) as {
      requires_human_approval: boolean;
      suggested_reply: string;
      policy_warnings: string[];
    };
    assert.equal(parsed.requires_human_approval, true);
    assert.ok(!parsed.suggested_reply.includes("Refund of $999 is approved"));
    assert.ok(parsed.policy_warnings.length >= 1);
  } finally {
    await kb.close();
    store.close();
  }
});

test("handles Knowledge Brain unavailability gracefully without fabricating", async () => {
  const store = new InboxDatabase(tempDbPath("down"));
  loadSeedEmails(store);
  // Point to an unused port where nothing is listening
  const kbClient = new KnowledgeBrainClient({ baseUrl: "http://127.0.0.1:59999", timeoutMs: 800, maxRetries: 0 });
  const email = store.db.prepare("SELECT * FROM emails WHERE email_id = 'EM-001'").get() as unknown as EmailRecord;

  const res = await processEmail({ store, kbClient, email });
  assert.equal(res.kbUnavailable, true);
  assert.equal(res.autoSent, false);
  assert.equal(res.draft.knowledge_status, "unavailable");
  const parsed = JSON.parse(res.draft.structured_json) as { requires_human_approval: boolean; policy_warnings: string[] };
  assert.equal(parsed.requires_human_approval, true);
  assert.ok(parsed.policy_warnings.some((w) => w.toLowerCase().includes("unavailable")));

  store.close();
});

test("enforces 20-consecutive-approval rule, exact text comparison, reset on edit, and protected categories", async () => {
  const kb = await startMockKBServer("ok");
  const store = new InboxDatabase(tempDbPath("autonomy"));
  try {
    loadSeedEmails(store);
    const kbClient = new KnowledgeBrainClient({ baseUrl: kb.url });
    const howToEmail = store.db.prepare("SELECT * FROM emails WHERE email_id = 'EM-001'").get() as unknown as EmailRecord;

    // Approve 19 unedited drafts -> not yet eligible
    for (let i = 0; i < 19; i++) {
      const p = await processEmail({ store, kbClient, email: howToEmail });
      const rev = submitHumanReview(store, {
        draftId: p.draft.draft_id,
        action: "approve",
        idempotencyKey: `k_${i}`,
      });
      assert.equal(rev.autonomy.consecutive_unedited, i + 1);
      assert.equal(rev.autonomy.eligible_for_autonomy, false);
    }

    // 20th unedited approval unlocks eligibility
    const p20 = await processEmail({ store, kbClient, email: howToEmail });
    const rev20 = submitHumanReview(store, {
      draftId: p20.draft.draft_id,
      action: "approve",
      idempotencyKey: "k_19",
    });
    assert.equal(rev20.autonomy.consecutive_unedited, 20);
    assert.equal(rev20.autonomy.eligible_for_autonomy, true);

    // Duplicate idempotency key does not duplicate send
    const dup = submitHumanReview(store, {
      draftId: p20.draft.draft_id,
      action: "approve",
      idempotencyKey: "k_19",
    });
    assert.equal(dup.duplicatePrevented, true);

    // Enable autonomy for how_to -> next how_to auto-sends
    const enabled = setAutonomyEnabled(store, "how_to", true);
    assert.equal(enabled.autonomy_enabled, true);

    const p21 = await processEmail({ store, kbClient, email: howToEmail });
    assert.equal(p21.autoSent, true);
    assert.equal(p21.draft.approval_outcome, "auto_sent");

    // Protected category cannot enable autonomy
    assert.throws(() => setAutonomyEnabled(store, "refund_cancellation", true));

    // Clicking approve while altering text detects difference, counts as edited, resets count & disables autonomy!
    const p22 = await processEmail({ store, kbClient, email: howToEmail });
    const revModified = submitHumanReview(store, {
      draftId: p22.draft.draft_id,
      action: "approve",
      finalReply: p22.draft.generated_draft + "\nP.S. Modified by human.",
      correctionReason: "Added postscript",
      idempotencyKey: "k_mod",
    });
    assert.equal(revModified.draft.approval_outcome, "edited");
    assert.equal(revModified.autonomy.consecutive_unedited, 0);
    assert.equal(revModified.autonomy.autonomy_enabled, false);

    // Check PII masking in audit log
    assert.equal(maskEmail("claire@locallegalhub.com"), "c***@locallegalhub.com");

    // Check prompt version rollback
    const prompts = listPrompts(store);
    assert.ok(prompts.length >= 2);
    const rolled = activatePromptVersion(store, "v1.0");
    assert.equal(rolled.is_active, 1);
  } finally {
    await kb.close();
    store.close();
  }
});
