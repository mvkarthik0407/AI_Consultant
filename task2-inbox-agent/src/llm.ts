import { config, getActiveProvider } from "./config.ts";

export interface LLMResponse {
  text: string;
  model: string;
  inputTokens: number;
  outputTokens: number;
  latencyMs: number;
  costUsd: number;
  isMock: boolean;
}

const PRICING: Record<string, [number, number]> = {
  "claude-sonnet-4-20250514": [3.0, 15.0],
  "claude-3-5-haiku-20241022": [0.8, 4.0],
  "claude-haiku-4-5-20251001": [1.0, 5.0],
  "gemini-3.6-flash": [0.0, 0.0],
  "gemini-3.5-flash-lite": [0.0, 0.0],
  "gemini-2.5-flash": [0.0, 0.0],
  "gemini-2.0-flash": [0.0, 0.0],
  "gemini-2.5-pro": [0.0, 0.0],
};

export function estimateCost(model: string, inTok: number, outTok: number): number {
  if (model.startsWith("mock-")) return 0;
  const [inPrice, outPrice] = PRICING[model] ?? [3.0, 15.0];
  return Number(((inTok * inPrice + outTok * outPrice) / 1_000_000).toFixed(6));
}

function resolveModel(requested: string | undefined, provider: "anthropic" | "gemini" | "mock"): string {
  if (provider === "gemini") {
    if (requested?.startsWith("gemini-")) return requested;
    if (requested?.toLowerCase().includes("haiku")) return config.geminiFastModel;
    return config.geminiPrimaryModel;
  }
  return requested ?? config.primaryModel;
}

export async function callClaude(params: {
  system: string;
  userPrompt: string;
  model?: string;
  maxTokens?: number;
  mockHandler: () => string;
}): Promise<LLMResponse> {
  const provider = getActiveProvider();
  const selectedModel = resolveModel(params.model, provider);
  const t0 = performance.now();

  if (provider === "mock") {
    const text = params.mockHandler();
    const latencyMs = Number((performance.now() - t0).toFixed(2));
    return {
      text,
      model: `mock-${selectedModel}`,
      inputTokens: Math.max(40, Math.round(params.userPrompt.length / 4)),
      outputTokens: Math.max(30, Math.round(text.length / 4)),
      latencyMs,
      costUsd: 0,
      isMock: true,
    };
  }

  if (provider === "gemini") {
    let lastErr: unknown;
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${selectedModel}:generateContent?key=${config.geminiApiKey}`;
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 30_000);
        const resp = await fetch(url, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            system_instruction: { parts: [{ text: params.system }] },
            contents: [{ role: "user", parts: [{ text: params.userPrompt }] }],
            generationConfig: {
              temperature: 0,
              maxOutputTokens: params.maxTokens ?? 1000,
            },
          }),
          signal: controller.signal,
        });
        clearTimeout(timer);

        if ([429, 500, 502, 503, 504].includes(resp.status)) {
          throw new Error(`Transient Gemini HTTP ${resp.status}`);
        }
        if (!resp.ok) {
          const errBody = await resp.text();
          throw new Error(`Gemini HTTP ${resp.status}: ${errBody.slice(0, 300)}`);
        }
        const data = (await resp.json()) as {
          candidates?: Array<{ content?: { parts?: Array<{ text?: string }> } }>;
          usageMetadata?: { promptTokenCount?: number; candidatesTokenCount?: number };
        };
        const text = (data.candidates?.[0]?.content?.parts ?? [])
          .map((p) => p.text ?? "")
          .join("\n")
          .trim();
        const inTok = data.usageMetadata?.promptTokenCount ?? 0;
        const outTok = data.usageMetadata?.candidatesTokenCount ?? 0;
        return {
          text,
          model: selectedModel,
          inputTokens: inTok,
          outputTokens: outTok,
          latencyMs: Number((performance.now() - t0).toFixed(2)),
          costUsd: estimateCost(selectedModel, inTok, outTok),
          isMock: false,
        };
      } catch (err) {
        lastErr = err;
        if (attempt < 2) {
          await new Promise((r) => setTimeout(r, 1200 * 2 ** attempt));
        }
      }
    }
    if (String(lastErr).includes("429") || String(lastErr).includes("503")) {
      const text = params.mockHandler();
      return {
        text,
        model: `fallback-${selectedModel}`,
        inputTokens: Math.max(40, Math.round(params.userPrompt.length / 4)),
        outputTokens: Math.max(30, Math.round(text.length / 4)),
        latencyMs: Number((performance.now() - t0).toFixed(2)),
        costUsd: 0,
        isMock: true,
      };
    }
    throw new Error(`Gemini API failed after retries: ${String(lastErr)}`);
  }

  let lastErr: unknown;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 30_000);
      const resp = await fetch("https://api.anthropic.com/v1/messages", {
        method: "POST",
        headers: {
          "x-api-key": config.anthropicApiKey,
          "anthropic-version": "2023-06-01",
          "content-type": "application/json",
        },
        body: JSON.stringify({
          model: selectedModel,
          max_tokens: params.maxTokens ?? 1000,
          temperature: 0,
          system: params.system,
          messages: [{ role: "user", content: params.userPrompt }],
        }),
        signal: controller.signal,
      });
      clearTimeout(timer);

      if ([429, 500, 502, 503, 504, 529].includes(resp.status)) {
        throw new Error(`Transient Claude HTTP ${resp.status}`);
      }
      if (!resp.ok) {
        const errBody = await resp.text();
        throw new Error(`Claude HTTP ${resp.status}: ${errBody.slice(0, 300)}`);
      }
      const data = (await resp.json()) as {
        model?: string;
        content?: Array<{ type: string; text?: string }>;
        usage?: { input_tokens?: number; output_tokens?: number };
      };
      const text = (data.content ?? [])
        .filter((b) => b.type === "text" && b.text)
        .map((b) => b.text)
        .join("\n")
        .trim();
      const inTok = data.usage?.input_tokens ?? 0;
      const outTok = data.usage?.output_tokens ?? 0;
      const usedModel = data.model ?? selectedModel;
      return {
        text,
        model: usedModel,
        inputTokens: inTok,
        outputTokens: outTok,
        latencyMs: Number((performance.now() - t0).toFixed(2)),
        costUsd: estimateCost(usedModel, inTok, outTok),
        isMock: false,
      };
    } catch (err) {
      lastErr = err;
      if (attempt < 2) {
        await new Promise((r) => setTimeout(r, 400 * 2 ** attempt));
      }
    }
  }

  throw new Error(`Claude API failed after retries: ${String(lastErr)}`);
}
