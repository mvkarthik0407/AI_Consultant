"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { INBOX_URL, KB_URL, SCOPE_URL, apiFetch } from "../lib/api";

interface ServiceHealth {
  ok: boolean;
  data?: Record<string, unknown>;
  error?: string;
}

export default function OverviewPage() {
  const [kb, setKb] = useState<ServiceHealth>({ ok: false });
  const [inbox, setInbox] = useState<ServiceHealth>({ ok: false });
  const [scope, setScope] = useState<ServiceHealth>({ ok: false });
  const [seeding, setSeeding] = useState(false);
  const [msg, setMsg] = useState("");

  const refresh = useCallback(async () => {
    const check = async (url: string): Promise<ServiceHealth> => {
      try {
        const data = await apiFetch<Record<string, unknown>>(url);
        return { ok: true, data };
      } catch (e) {
        return { ok: false, error: e instanceof Error ? e.message : String(e) };
      }
    };
    const [k, i, s] = await Promise.all([
      check(`${KB_URL}/health`),
      check(`${INBOX_URL}/health`),
      check(`${SCOPE_URL}/health`),
    ]);
    setKb(k);
    setInbox(i);
    setScope(s);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function seedKnowledge() {
    setSeeding(true);
    setMsg("");
    try {
      const res = await apiFetch<{ added: number; total: number }>(`${KB_URL}/demo/seed`, {
        method: "POST",
      });
      setMsg(`Seeded Knowledge Brain: ${res.added} added (${res.total} sample articles).`);
      await refresh();
    } catch (e) {
      setMsg(`Seed error: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setSeeding(false);
    }
  }

  return (
    <div>
      <h1>AI Tech Consultant — Unified Control Plane</h1>
      <p className="muted">
        One shared Knowledge Brain API (Task 1, Python) powering the Inbox Agent (Task 2, TypeScript)
        and Meeting-to-Scope Agent Team (Task 3, Python).
      </p>

      {msg && <div className="banner-warn">{msg}</div>}

      <div style={{ display: "flex", gap: 10, marginBottom: 20 }}>
        <button className="btn" onClick={refresh}>Refresh Health</button>
        <button className="btn primary" onClick={seedKnowledge} disabled={seeding || !kb.ok}>
          {seeding ? "Seeding..." : "Seed Sample Knowledge Corpus"}
        </button>
      </div>

      <div className="grid-3">
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3>Task 1: Knowledge Brain</h3>
            <span className={`badge ${kb.ok ? "ok" : "err"}`}>{kb.ok ? "ONLINE :8001" : "OFFLINE"}</span>
          </div>
          {kb.ok ? (
            <ul className="muted">
              <li>Active Articles: {String(kb.data?.active_articles ?? 0)}</li>
              <li>Indexed Chunks: {String(kb.data?.total_chunks ?? 0)}</li>
              <li>Images Indexed: {String(kb.data?.total_images ?? 0)}</li>
              <li>Open Escalations: {String(kb.data?.open_escalations ?? 0)}</li>
              <li>LLM Mode: {String(kb.data?.llm_mode ?? "mock")}</li>
            </ul>
          ) : (
            <p className="banner-err">Unavailable: {kb.error}</p>
          )}
          <Link href="/knowledge" className="btn" style={{ display: "inline-block" }}>
            Open Knowledge Chat
          </Link>
        </div>

        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3>Task 2: Inbox Agent</h3>
            <span className={`badge ${inbox.ok ? "ok" : "err"}`}>{inbox.ok ? "ONLINE :8002" : "OFFLINE"}</span>
          </div>
          {inbox.ok ? (
            <ul className="muted">
              <li>Loaded Emails: {String(inbox.data?.total_emails ?? 0)}</li>
              <li>Generated Drafts: {String(inbox.data?.total_drafts ?? 0)}</li>
              <li>
                Task 1 Link:{" "}
                {inbox.data?.knowledge_brain_connected ? "Connected" : "Disconnected"}
              </li>
              <li>LLM Mode: {String(inbox.data?.llm_mode ?? "mock")}</li>
            </ul>
          ) : (
            <p className="banner-err">Unavailable: {inbox.error}</p>
          )}
          <Link href="/inbox" className="btn" style={{ display: "inline-block" }}>
            Open Inbox Review
          </Link>
        </div>

        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3>Task 3: Meeting to Scope</h3>
            <span className={`badge ${scope.ok ? "ok" : "err"}`}>{scope.ok ? "ONLINE :8003" : "OFFLINE"}</span>
          </div>
          {scope.ok ? (
            <ul className="muted">
              <li>Projects: {String(scope.data?.total_projects ?? 0)}</li>
              <li>Scope Versions: {String(scope.data?.total_scope_versions ?? 0)}</li>
              <li>
                Task 1 Link:{" "}
                {scope.data?.knowledge_brain_connected ? "Connected" : "Disconnected"}
              </li>
              <li>LLM Mode: {String(scope.data?.llm_mode ?? "mock")}</li>
            </ul>
          ) : (
            <p className="banner-err">Unavailable: {scope.error}</p>
          )}
          <Link href="/scope" className="btn" style={{ display: "inline-block" }}>
            Open Scope Builder
          </Link>
        </div>
      </div>
    </div>
  );
}
