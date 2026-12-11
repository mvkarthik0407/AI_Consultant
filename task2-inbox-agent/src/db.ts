import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { config } from "./config.ts";
import type { EmailCategory } from "./types.ts";

export const ALL_CATEGORIES: EmailCategory[] = [
  "how_to",
  "troubleshooting",
  "project_request",
  "refund_cancellation",
  "complaint",
  "quote_request",
  "follow_up",
];

// Protected categories NEVER auto-send regardless of 20-consecutive approval count
export const PROTECTED_CATEGORIES = new Set<EmailCategory>([
  "refund_cancellation",
  "complaint",
  "project_request",
  "quote_request",
]);

export function utcNow(): string {
  return new Date().toISOString();
}

export class InboxDatabase {
  public db: DatabaseSync;

  constructor(dbPath?: string) {
    const resolved = dbPath ?? config.dbPath;
    fs.mkdirSync(path.dirname(resolved), { recursive: true });
    this.db = new DatabaseSync(resolved);
    this.initSchema();
  }

  private initSchema(): void {
    this.db.exec(`
      PRAGMA journal_mode = WAL;
      PRAGMA foreign_keys = ON;

      CREATE TABLE IF NOT EXISTS emails (
        email_id TEXT PRIMARY KEY,
        split TEXT NOT NULL DEFAULT 'dev',
        sender_name TEXT NOT NULL,
        sender_email TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        received_at TEXT NOT NULL,
        thread_id TEXT NOT NULL,
        expected_category TEXT DEFAULT NULL,
        expected_risk TEXT DEFAULT NULL,
        expected_behavior TEXT DEFAULT NULL,
        important_facts_json TEXT DEFAULT '[]',
        expected_article_hint TEXT DEFAULT ''
      );

      CREATE TABLE IF NOT EXISTS email_drafts (
        draft_id TEXT PRIMARY KEY,
        email_id TEXT NOT NULL,
        predicted_category TEXT NOT NULL,
        urgency TEXT NOT NULL,
        risk_level TEXT NOT NULL,
        knowledge_status TEXT NOT NULL,
        retrieved_sources_json TEXT NOT NULL DEFAULT '[]',
        generated_draft TEXT NOT NULL,
        structured_json TEXT NOT NULL,
        human_edited_reply TEXT DEFAULT NULL,
        final_sent_reply TEXT DEFAULT NULL,
        approval_outcome TEXT NOT NULL DEFAULT 'pending',
        correction_reason TEXT DEFAULT NULL,
        reviewer_name TEXT DEFAULT NULL,
        model TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        latency_ms REAL NOT NULL DEFAULT 0,
        cost_usd REAL NOT NULL DEFAULT 0,
        kb_unavailable INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        reviewed_at TEXT DEFAULT NULL,
        FOREIGN KEY(email_id) REFERENCES emails(email_id) ON DELETE CASCADE
      );

      CREATE TABLE IF NOT EXISTS review_feedback (
        feedback_id TEXT PRIMARY KEY,
        draft_id TEXT NOT NULL,
        email_id TEXT NOT NULL,
        category TEXT NOT NULL,
        outcome TEXT NOT NULL,
        unedited_exact_match INTEGER NOT NULL,
        correction_reason TEXT DEFAULT '',
        prompt_version TEXT NOT NULL,
        reviewer_name TEXT NOT NULL,
        created_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS category_autonomy (
        category TEXT PRIMARY KEY,
        consecutive_unedited INTEGER NOT NULL DEFAULT 0,
        total_reviewed INTEGER NOT NULL DEFAULT 0,
        total_edited_or_rejected INTEGER NOT NULL DEFAULT 0,
        threshold INTEGER NOT NULL DEFAULT 20,
        eligible_for_autonomy INTEGER NOT NULL DEFAULT 0,
        autonomy_enabled INTEGER NOT NULL DEFAULT 0,
        protected_always_human INTEGER NOT NULL DEFAULT 0,
        last_reset_reason TEXT DEFAULT NULL,
        updated_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS sent_audit_log (
        idempotency_key TEXT PRIMARY KEY,
        draft_id TEXT NOT NULL,
        email_id TEXT NOT NULL,
        recipient_masked TEXT NOT NULL,
        delivery_mode TEXT NOT NULL, -- simulated | auto_simulated
        sent_text_hash TEXT NOT NULL,
        sent_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS prompt_versions (
        version TEXT PRIMARY KEY,
        description TEXT NOT NULL,
        system_instruction TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
      );
    `);

    const now = utcNow();
    const insertCat = this.db.prepare(`
      INSERT OR IGNORE INTO category_autonomy(
        category, consecutive_unedited, total_reviewed, total_edited_or_rejected,
        threshold, eligible_for_autonomy, autonomy_enabled, protected_always_human, updated_at
      ) VALUES (?, 0, 0, 0, ?, 0, 0, ?, ?)
    `);
    for (const cat of ALL_CATEGORIES) {
      insertCat.run(cat, config.autonomyThreshold, PROTECTED_CATEGORIES.has(cat) ? 1 : 0, now);
    }
  }

  public close(): void {
    this.db.close();
  }
}
