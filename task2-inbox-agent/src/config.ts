import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const TASK2_ROOT = path.resolve(__dirname, "..");
export const REPO_ROOT = path.resolve(TASK2_ROOT, "..");

const rootEnvPath = path.join(REPO_ROOT, ".env");
if (fs.existsSync(rootEnvPath) && typeof process.loadEnvFile === "function") {
  process.loadEnvFile(rootEnvPath);
}

export const config = {
  host: process.env.INBOX_AGENT_HOST ?? "127.0.0.1",
  port: Number(process.env.INBOX_AGENT_PORT ?? "8002"),
  knowledgeBrainUrl: process.env.KNOWLEDGE_BRAIN_URL ?? "http://127.0.0.1:8001",
  apiTimeoutMs: Number(process.env.INBOX_API_TIMEOUT_MS ?? "15000"),
  dbPath: process.env.INBOX_DB_PATH ?? path.join(REPO_ROOT, "data", "inbox_agent.db"),
  autonomyThreshold: Number(process.env.INBOX_AUTONOMY_THRESHOLD ?? "20"),
  anthropicApiKey: process.env.ANTHROPIC_API_KEY ?? "",
  geminiApiKey: process.env.GEMINI_API_KEY ?? "",
  llmProvider: process.env.LLM_PROVIDER ?? "auto",
  llmMode: process.env.LLM_MODE ?? "auto",
  primaryModel: process.env.CLAUDE_PRIMARY_MODEL ?? "claude-sonnet-4-20250514",
  fastModel: process.env.CLAUDE_FAST_MODEL ?? "claude-3-5-haiku-20241022",
  geminiPrimaryModel: process.env.GEMINI_PRIMARY_MODEL ?? "gemini-3.6-flash",
  geminiFastModel: process.env.GEMINI_FAST_MODEL ?? "gemini-3.5-flash-lite",
};

export function getActiveProvider(): "anthropic" | "gemini" | "mock" {
  if (config.llmMode === "mock" || config.llmProvider === "mock") return "mock";
  if (config.llmProvider === "anthropic") return config.anthropicApiKey ? "anthropic" : "mock";
  if (config.llmProvider === "gemini") return config.geminiApiKey ? "gemini" : "mock";
  if (config.anthropicApiKey) return "anthropic";
  if (config.geminiApiKey) return "gemini";
  return "mock";
}

export function isLiveLLM(): boolean {
  return getActiveProvider() !== "mock";
}
