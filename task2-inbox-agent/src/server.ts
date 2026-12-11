import http from "node:http";
import { URL } from "node:url";
import { config, getActiveProvider } from "./config.ts";
import { InboxDatabase } from "./db.ts";
import { activatePromptVersion, ensureDefaultPrompts, listPrompts } from "./drafting/prompts.ts";
import { loadSeedEmails, processEmail } from "./email/pipeline.ts";
import { getAutonomyStatuses, setAutonomyEnabled } from "./feedback/autonomy.ts";
import { submitHumanReview } from "./feedback/store.ts";
import { KnowledgeBrainClient } from "./knowledge-client/client.ts";
import type { EmailCategory, EmailRecord } from "./types.ts";

function sendJson(res: http.ServerResponse, status: number, body: unknown): void {
  res.writeHead(status, {
    "content-type": "application/json",
    "access-control-allow-origin": "*",
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers": "content-type",
  });
  res.end(JSON.stringify(body));
}

async function readJsonBody<T = Record<string, unknown>>(req: http.IncomingMessage): Promise<T> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    chunks.push(chunk as Buffer);
  }
  const raw = Buffer.concat(chunks).toString("utf-8").trim();
  return (raw ? JSON.parse(raw) : {}) as T;
}

export function createInboxServer(opts?: { dbPath?: string; kbUrl?: string }) {
  const store = new InboxDatabase(opts?.dbPath);
  const kbClient = new KnowledgeBrainClient({ baseUrl: opts?.kbUrl });
  ensureDefaultPrompts(store);
  loadSeedEmails(store);

  const server = http.createServer(async (req, res) => {
    if (req.method === "OPTIONS") {
      sendJson(res, 204, {});
      return;
    }

    const url = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);
    const pathname = url.pathname;

    try {
      if (req.method === "GET" && pathname === "/health") {
        const kbHealth = await kbClient.checkHealth();
        const emailCount = (store.db.prepare("SELECT COUNT(*) AS n FROM emails").get() as { n: number }).n;
        const draftCount = (store.db.prepare("SELECT COUNT(*) AS n FROM email_drafts").get() as { n: number }).n;
        sendJson(res, 200, {
          status: "ok",
          service: "task2-inbox-agent",
          llm_mode: getActiveProvider(),
          knowledge_brain_connected: kbHealth.ok,
          knowledge_brain_error: kbHealth.error ?? null,
          total_emails: emailCount,
          total_drafts: draftCount,
        });
        return;
      }

      if (req.method === "GET" && pathname === "/emails") {
        const split = url.searchParams.get("split");
        const category = url.searchParams.get("category");
        const emails = store.db
          .prepare("SELECT * FROM emails ORDER BY received_at DESC")
          .all() as Array<Record<string, unknown>>;

        const drafts = store.db
          .prepare(
            `SELECT d1.* FROM email_drafts d1
             INNER JOIN (
               SELECT email_id, MAX(created_at) AS max_dt
               FROM email_drafts GROUP BY email_id
             ) d2 ON d1.email_id = d2.email_id AND d1.created_at = d2.max_dt`,
          )
          .all() as Array<Record<string, unknown>>;
        const draftMap = new Map(drafts.map((d) => [String(d.email_id), d]));

        let joined = emails.map((e) => ({
          ...e,
          important_facts: JSON.parse(String(e.important_facts_json ?? "[]")),
          latest_draft: draftMap.get(String(e.email_id)) ?? null,
        }));
        if (split) joined = joined.filter((e) => (e as Record<string, unknown>).split === split);
        if (category) joined = joined.filter((e) => (e as Record<string, unknown>).expected_category === category);
        sendJson(res, 200, { emails: joined, total: joined.length });
        return;
      }

      const processMatch = pathname.match(/^\/emails\/([^/]+)\/process$/);
      if (req.method === "POST" && processMatch) {
        const emailId = decodeURIComponent(processMatch[1]);
        const row = store.db
          .prepare("SELECT * FROM emails WHERE email_id = ?")
          .get(emailId) as unknown as EmailRecord | undefined;
        if (!row) {
          sendJson(res, 404, { error: "Email not found" });
          return;
        }
        const body = await readJsonBody<{ model?: string }>(req);
        const result = await processEmail({ store, kbClient, email: row, model: body.model });
        sendJson(res, 200, result);
        return;
      }

      if (req.method === "POST" && pathname === "/emails/process-batch") {
        const body = await readJsonBody<{ limit?: number; split?: string; model?: string }>(req);
        const limit = Math.min(Number(body.limit ?? 10), 60);
        const rows = (
          body.split
            ? store.db.prepare("SELECT * FROM emails WHERE split = ? LIMIT ?").all(body.split, limit)
            : store.db.prepare("SELECT * FROM emails LIMIT ?").all(limit)
        ) as unknown as EmailRecord[];

        const results = [];
        for (const email of rows) {
          results.push(await processEmail({ store, kbClient, email, model: body.model }));
        }
        sendJson(res, 200, { processed: results.length, results });
        return;
      }

      const reviewMatch = pathname.match(/^\/emails\/([^/]+)\/review$/);
      if (req.method === "POST" && reviewMatch) {
        const body = await readJsonBody<{
          draft_id: string;
          action: "approve" | "edit" | "reject" | "escalate";
          final_reply?: string;
          correction_reason?: string;
          reviewer_name?: string;
          idempotency_key?: string;
        }>(req);

        const result = submitHumanReview(store, {
          draftId: body.draft_id,
          action: body.action,
          finalReply: body.final_reply,
          correctionReason: body.correction_reason,
          reviewerName: body.reviewer_name,
          idempotencyKey: body.idempotency_key,
        });
        sendJson(res, 200, result);
        return;
      }

      if (req.method === "GET" && pathname === "/autonomy") {
        sendJson(res, 200, { categories: getAutonomyStatuses(store) });
        return;
      }

      const toggleMatch = pathname.match(/^\/autonomy\/([^/]+)\/toggle$/);
      if (req.method === "POST" && toggleMatch) {
        const cat = decodeURIComponent(toggleMatch[1]) as EmailCategory;
        const body = await readJsonBody<{ enabled: boolean }>(req);
        const updated = setAutonomyEnabled(store, cat, Boolean(body.enabled));
        sendJson(res, 200, updated);
        return;
      }

      if (req.method === "GET" && pathname === "/feedback") {
        const feedback = store.db
          .prepare("SELECT * FROM review_feedback ORDER BY created_at DESC LIMIT 100")
          .all();
        const audit = store.db
          .prepare("SELECT * FROM sent_audit_log ORDER BY sent_at DESC LIMIT 100")
          .all();
        sendJson(res, 200, { feedback, sent_audit_log: audit });
        return;
      }

      if (req.method === "GET" && pathname === "/prompts") {
        sendJson(res, 200, { prompts: listPrompts(store) });
        return;
      }

      if (req.method === "POST" && pathname === "/prompts/activate") {
        const body = await readJsonBody<{ version: string }>(req);
        const activated = activatePromptVersion(store, body.version);
        sendJson(res, 200, activated);
        return;
      }

      sendJson(res, 404, { error: "Route not found" });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      sendJson(res, 400, { error: msg });
    }
  });

  return { server, store, kbClient };
}

const isMain = process.argv[1]?.endsWith("server.ts");
if (isMain) {
  const { server } = createInboxServer();
  server.listen(config.port, config.host, () => {
    console.log(`Task 2 Inbox Agent listening on http://${config.host}:${config.port}`);
  });
}
