import { config } from "../config.ts";
import type { KnowledgeQueryResult } from "../types.ts";

export interface KnowledgeClientOptions {
  baseUrl?: string;
  timeoutMs?: number;
  maxRetries?: number;
}

export class KnowledgeBrainClient {
  private baseUrl: string;
  private timeoutMs: number;
  private maxRetries: number;

  constructor(opts: KnowledgeClientOptions = {}) {
    this.baseUrl = (opts.baseUrl ?? config.knowledgeBrainUrl).replace(/\/+$/, "");
    this.timeoutMs = opts.timeoutMs ?? config.apiTimeoutMs;
    this.maxRetries = opts.maxRetries ?? 2;
  }

  async checkHealth(): Promise<{ ok: boolean; status?: string; activeArticles?: number; error?: string }> {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), Math.min(this.timeoutMs, 4000));
      const resp = await fetch(`${this.baseUrl}/health`, { signal: controller.signal });
      clearTimeout(timer);
      if (!resp.ok) {
        return { ok: false, error: `HTTP ${resp.status}` };
      }
      const data = (await resp.json()) as { status: string; active_articles: number };
      return { ok: true, status: data.status, activeArticles: data.active_articles };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) };
    }
  }

  async query(question: string, topK = 5): Promise<KnowledgeQueryResult> {
    const t0 = performance.now();
    let lastError = "";

    for (let attempt = 0; attempt <= this.maxRetries; attempt++) {
      try {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), this.timeoutMs);
        const resp = await fetch(`${this.baseUrl}/query`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            question,
            top_k: topK,
            retrieval_mode: "hybrid",
            include_images: true,
            auto_escalate: true,
            caller: "task2-inbox-agent",
          }),
          signal: controller.signal,
        });
        clearTimeout(timer);

        if ([502, 503, 504].includes(resp.status)) {
          lastError = `Knowledge Brain returned HTTP ${resp.status}`;
          if (attempt < this.maxRetries) {
            await new Promise((r) => setTimeout(r, 250 * 2 ** attempt));
            continue;
          }
          break;
        }

        if (!resp.ok) {
          const text = await resp.text();
          return {
            ok: false,
            unavailable: false,
            error: `HTTP ${resp.status}: ${text.slice(0, 200)}`,
            status: "error",
            answer: "",
            sources: [],
            image_references: [],
            confidence: null,
            needs_human: true,
            escalation_id: null,
            latency_ms: Number((performance.now() - t0).toFixed(2)),
          };
        }

        const data = (await resp.json()) as {
          status: "answered" | "insufficient_evidence" | "error";
          answer: string;
          sources: KnowledgeQueryResult["sources"];
          image_references: KnowledgeQueryResult["image_references"];
          confidence: number | null;
          needs_human: boolean;
          escalation_id: string | null;
          latency_ms: number;
        };

        return {
          ok: true,
          status: data.status,
          answer: data.answer,
          sources: data.sources ?? [],
          image_references: data.image_references ?? [],
          confidence: data.confidence ?? null,
          needs_human: Boolean(data.needs_human),
          escalation_id: data.escalation_id ?? null,
          latency_ms: Number((performance.now() - t0).toFixed(2)),
        };
      } catch (err) {
        lastError = err instanceof Error ? err.message : String(err);
        if (attempt < this.maxRetries) {
          await new Promise((r) => setTimeout(r, 250 * 2 ** attempt));
          continue;
        }
      }
    }

    return {
      ok: false,
      unavailable: true,
      error: lastError || "Knowledge Brain service unavailable",
      status: "error",
      answer: "",
      sources: [],
      image_references: [],
      confidence: null,
      needs_human: true,
      escalation_id: null,
      latency_ms: Number((performance.now() - t0).toFixed(2)),
    };
  }

  async escalate(question: string, reason: string, evidenceSummary = ""): Promise<string | null> {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      const resp = await fetch(`${this.baseUrl}/escalations`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          question,
          reason,
          evidence_summary: evidenceSummary,
          caller: "task2-inbox-agent",
        }),
        signal: controller.signal,
      });
      clearTimeout(timer);
      if (!resp.ok) return null;
      const data = (await resp.json()) as { escalation_id?: string };
      return data.escalation_id ?? null;
    } catch {
      return null;
    }
  }
}
