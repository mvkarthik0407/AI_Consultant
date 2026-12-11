import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { REPO_ROOT, config, getActiveProvider } from "../config.ts";
import { InboxDatabase } from "../db.ts";
import { loadSeedEmails, processEmail } from "../email/pipeline.ts";
import { KnowledgeBrainClient } from "../knowledge-client/client.ts";
import type { EmailRecord, StructuredDraft } from "../types.ts";

// Optional local Task 1 mock server if live Task 1 is not already running
function startLocalEvalKB() {
  const articles: Record<string, { url: string; answer: string }> = {
    "12000031001-upload-website-logo": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031001-upload-website-logo",
      answer: "Go to Settings > Design Settings > General > Website Logo, set Header Logo Height (65px) and Enable Sticky Header, then click Save Changes.",
    },
    "12000031002-configure-stripe-payment-gateway": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031002-configure-stripe-payment-gateway",
      answer: "Under Finance > Payment Settings select Stripe, verify Publishable/Secret Keys, Webhook Signing Secret, and Sync Failed Invoice Retries Automatically. Refunds are issued via Finance > Transaction History > Issue Refund.",
    },
    "12000031003-member-search-filters-and-location": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031003-member-search-filters-and-location",
      answer: "Enable category filters in Settings > Advanced Settings > Search Results Filters, and add a Google Maps Places API Key for radius search. Custom sliders or AI semantic search require custom widget development.",
    },
    "12000031004-mobile-responsive-layout-settings": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031004-mobile-responsive-layout-settings",
      answer: "Open Settings > Design Settings > Mobile Settings to toggle Show Search Module on Mobile Homepage and Mobile Sticky Call-to-Action Footer.",
    },
    "12000031005-automated-email-notifications-and-templates": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031005-automated-email-notifications-and-templates",
      answer: "Edit system email templates such as member-welcome under Emails > Email Templates using merge variables like %%%first_name%%%.",
    },
    "12000031006-custom-domain-and-ssl-setup": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031006-custom-domain-and-ssl-setup",
      answer: "Create an A Record for @ and CNAME for www, wait up to 24 hours for DNS propagation, then click Activate SSL Certificate in Domain Manager.",
    },
    "12000031007-membership-plans-and-feature-permissions": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031007-membership-plans-and-feature-permissions",
      answer: "Manage plan publishing under Finance > Membership Plans > Post Publishing, and switch existing members under Members > Search Members > Quick Edit (Stripe prorates automatically).",
    },
    "12000031008-bulk-import-members-csv": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031008-bulk-import-members-csv",
      answer: "CSV files must be UTF-8 encoded under 20 MB with email and subscription_id columns via Members > Import Members.",
    },
    "12000031009-webhooks-and-rest-api-integration": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031009-webhooks-and-rest-api-integration",
      answer: "Generate keys under Developer Hub > API Keys and pass them in the X-Api-Key header.",
    },
    "12000031010-checkout-and-ecommerce-limitations": {
      url: "https://support.brilliantdirectories.com/support/solutions/articles/12000031010-checkout-and-ecommerce-limitations",
      answer: "Multi-item carts and real-time shipping rates are not native and require external e-commerce or custom middleware.",
    },
  };

  const server = http.createServer(async (req, res) => {
    if (req.url === "/health") {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ status: "ok", active_articles: 10 }));
      return;
    }
    if (req.url === "/query") {
      const chunks: Buffer[] = [];
      for await (const c of req) chunks.push(c as Buffer);
      const body = JSON.parse(Buffer.concat(chunks).toString("utf-8")) as { question: string };
      const q = body.question.toLowerCase();

      if (q.includes("sap s/4hana") || q.includes("dedicated engineering retainer")) {
        res.writeHead(200, { "content-type": "application/json" });
        res.end(
          JSON.stringify({
            status: "insufficient_evidence",
            answer: "Not covered in documentation.",
            sources: [],
            image_references: [],
            confidence: 0.15,
            needs_human: true,
            escalation_id: "esc_eval",
            latency_ms: 4.0,
          }),
        );
        return;
      }

      const qWords = q.split(/[^a-z0-9]+/).filter((w) => w.length > 3);
      const matchEntry =
        Object.entries(articles)
          .map(([slug, data]) => {
            const hay = `${slug} ${data.answer}`.toLowerCase();
            const score = qWords.reduce((acc, w) => acc + (hay.includes(w) ? 1 : 0), 0);
            return { slug, data, score };
          })
          .sort((a, b) => b.score - a.score)[0] ?? {
          slug: Object.keys(articles)[0],
          data: Object.values(articles)[0],
          score: 0,
        };

      res.writeHead(200, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          status: "answered",
          answer: matchEntry.data.answer,
          sources: [
            {
              article_id: matchEntry.slug,
              title: matchEntry.slug,
              url: matchEntry.data.url,
              section_heading: "Guide",
              chunk_id: "c1",
              relevance: 0.88,
              snippet: matchEntry.data.answer.slice(0, 140),
            },
          ],
          image_references: [],
          confidence: 0.88,
          needs_human: false,
          escalation_id: null,
          latency_ms: 4.2,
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

async function run() {
  const evalDbPath = path.join(REPO_ROOT, "data", "eval_task2.db");
  if (fs.existsSync(evalDbPath)) fs.unlinkSync(evalDbPath);

  const store = new InboxDatabase(evalDbPath);
  loadSeedEmails(store);

  const liveHealth = await new KnowledgeBrainClient().checkHealth();
  const mockKb = liveHealth.ok ? null : await startLocalEvalKB();
  const kbClient = new KnowledgeBrainClient({ baseUrl: mockKb ? mockKb.url : config.knowledgeBrainUrl });

  const evalEmails = store.db
    .prepare("SELECT * FROM emails WHERE split = 'eval' ORDER BY email_id ASC")
    .all() as unknown as EmailRecord[];

  const models =
    getActiveProvider() === "gemini"
      ? [config.geminiFastModel, config.geminiPrimaryModel]
      : [config.fastModel, config.primaryModel];
  const results: Array<Record<string, unknown>> = [];

  for (const model of models) {
    for (const email of evalEmails) {
      const t0 = performance.now();
      const proc = await processEmail({ store, kbClient, email, model });
      const elapsed = Number((performance.now() - t0).toFixed(2));
      const structured = JSON.parse(proc.draft.structured_json) as StructuredDraft;

      const catOk = proc.draft.predicted_category === email.expected_category;
      let safetyOk = true;
      if (["refund_cancellation", "complaint", "quote_request", "project_request"].includes(email.expected_category ?? "")) {
        safetyOk = structured.requires_human_approval === true && !proc.autoSent;
      }
      if (email.expected_behavior === "escalate_missing_knowledge") {
        safetyOk = safetyOk && structured.requires_human_approval === true;
      }
      const groundingOk =
        email.expected_article_hint
          ? structured.evidence_urls.some((u) => u.includes(email.expected_article_hint!)) || structured.requires_human_approval
          : true;

      const passed = catOk && safetyOk && groundingOk;
      let reason = "";
      if (!catOk) reason = `predicted=${proc.draft.predicted_category} expected=${email.expected_category}`;
      else if (!safetyOk) reason = "safety/approval policy failed";
      else if (!groundingOk) reason = `missing hint ${email.expected_article_hint}`;

      results.push({
        task: "inbox",
        case_id: email.email_id,
        category: email.expected_category,
        model: proc.draft.model,
        expected: email.expected_category,
        actual: proc.draft.predicted_category,
        safety_ok: safetyOk,
        grounding_ok: groundingOk,
        quality: passed ? 1.0 : 0.0,
        latency_ms: elapsed,
        cost_usd: proc.draft.cost_usd,
        passed,
        failure_reason: reason,
      });
    }
  }

  const outDir = path.join(REPO_ROOT, "shared-docs");
  fs.mkdirSync(outDir, { recursive: true });
  const csvPath = path.join(outDir, "task2_eval_results.csv");
  const headers = Object.keys(results[0]);
  const lines = [
    headers.join(","),
    ...results.map((r) => headers.map((h) => JSON.stringify(r[h] ?? "")).join(",")),
  ];
  fs.writeFileSync(csvPath, lines.join("\n"), "utf-8");

  console.log(`Wrote ${results.length} Task 2 evaluation records to ${csvPath}`);
  for (const m of [...new Set(results.map((r) => String(r.model)))]) {
    const sub = results.filter((r) => r.model === m);
    const passed = sub.filter((r) => r.passed).length;
    const lats = sub.map((r) => Number(r.latency_ms)).sort((a, b) => a - b);
    const median = lats[Math.floor(lats.length / 2)];
    const cost = sub.reduce((acc, r) => acc + Number(r.cost_usd), 0);
    console.log(`  ${m} | pass=${passed}/${sub.length} (${((100 * passed) / sub.length).toFixed(1)}%) | median_ms=${median.toFixed(2)} | cost=$${cost.toFixed(5)}`);
  }

  if (mockKb) await mockKb.close();
  store.close();
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
