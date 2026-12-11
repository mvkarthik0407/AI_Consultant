"use client";

import { useCallback, useEffect, useState } from "react";
import { KB_URL, apiFetch } from "../../lib/api";

interface QueryRes {
  request_id: string;
  answer: string;
  status: string;
  confidence: number | null;
  needs_human: boolean;
  escalation_id: string | null;
  escalation_reason: string | null;
  model: string;
  latency_ms: number;
  sources: Array<{ title: string; url: string; section_heading: string; relevance: number; snippet: string }>;
  image_references: Array<{ image_id: string; image_url: string; description: string; uncertain: boolean }>;
}

interface Escalation {
  escalation_id: string;
  question: string;
  reason: string;
  status: string;
  expert_name?: string;
  expert_answer?: string;
}

export default function KnowledgePage() {
  const [question, setQuestion] = useState("How do I update my website logo in Design Settings?");
  const [mode, setMode] = useState<"hybrid" | "semantic" | "keyword">("hybrid");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<QueryRes | null>(null);
  const [statusData, setStatusData] = useState<Record<string, unknown> | null>(null);
  const [escalations, setEscalations] = useState<Escalation[]>([]);
  const [expertAnswer, setExpertAnswer] = useState<Record<string, string>>({});

  const loadMeta = useCallback(async () => {
    try {
      const [st, esc] = await Promise.all([
        apiFetch<Record<string, unknown>>(`${KB_URL}/ingestion/status`),
        apiFetch<{ escalations: Escalation[] }>(`${KB_URL}/escalations`),
      ]);
      setStatusData(st);
      setEscalations(esc.escalations);
      setError("");
    } catch (e) {
      setError(`Knowledge service unavailable (${e instanceof Error ? e.message : String(e)})`);
    }
  }, []);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  async function askQuestion(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const res = await apiFetch<QueryRes>(`${KB_URL}/query`, {
        method: "POST",
        body: JSON.stringify({ question, retrieval_mode: mode, top_k: 6, include_images: true }),
      });
      setResult(res);
      await loadMeta();
    } catch (err) {
      setError(`Knowledge service unavailable: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setLoading(false);
    }
  }

  async function resolveEsc(escId: string) {
    const ans = (expertAnswer[escId] ?? "").trim();
    if (!ans) return;
    await apiFetch(`${KB_URL}/escalations/${escId}/resolve`, {
      method: "POST",
      body: JSON.stringify({
        expert_name: "Senior Support Lead",
        answer: ans,
        scope: "global",
        approved_for_retrieval: true,
      }),
    });
    await loadMeta();
  }

  async function seedSample() {
    await apiFetch(`${KB_URL}/demo/seed`, { method: "POST" });
    await loadMeta();
  }

  return (
    <div>
      <h1>Screen 1 — Knowledge Brain Chat & Ingestion</h1>
      {error && <div className="banner-err">{error}</div>}

      <div className="grid-2">
        <div className="card">
          <h2>Ask Product Knowledge</h2>
          <form onSubmit={askQuestion} style={{ display: "grid", gap: 10 }}>
            <textarea
              rows={3}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about Brilliant Directories features, screenshots, billing, or unsupported topics..."
            />
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <select value={mode} onChange={(e) => setMode(e.target.value as typeof mode)} style={{ maxWidth: 180 }}>
                <option value="hybrid">Hybrid (Vector + BM25)</option>
                <option value="semantic">Semantic Vector</option>
                <option value="keyword">Keyword (FTS5 BM25)</option>
              </select>
              <button className="btn primary" type="submit" disabled={loading}>
                {loading ? "Querying..." : "Ask Knowledge Brain"}
              </button>
              <button className="btn" type="button" onClick={seedSample}>
                Seed Corpus
              </button>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button type="button" className="btn" onClick={() => setQuestion("Where is the Sync Failed Invoice Retries Automatically checkbox?")}>
                Try Screenshot Query
              </button>
              <button type="button" className="btn" onClick={() => setQuestion("How do I configure SAP S/4HANA barcode sync?")}>
                Try Escalation (Missing) Query
              </button>
            </div>
          </form>

          {result && (
            <div style={{ marginTop: 18 }}>
              <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
                <span className={`badge ${result.status === "answered" ? "ok" : "warn"}`}>
                  {result.status.toUpperCase()}
                </span>
                <span className="muted">
                  Model: {result.model} · Confidence: {result.confidence ?? "N/A"} · {result.latency_ms}ms
                </span>
              </div>

              {result.needs_human && (
                <div className="banner-warn">
                  Escalated for human expert review (ID: <strong>{result.escalation_id}</strong>) — {result.escalation_reason}
                </div>
              )}

              <pre>{result.answer}</pre>

              {result.sources.length > 0 && (
                <div>
                  <h4>Cited Articles</h4>
                  <ul>
                    {result.sources.map((s) => (
                      <li key={s.url}>
                        <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a>{" "}
                        <span className="muted">({s.section_heading} · rel {s.relevance})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {result.image_references.length > 0 && (
                <div>
                  <h4>Referenced Screenshots (Vision Context)</h4>
                  {result.image_references.map((img) => (
                    <div key={img.image_id} className="card" style={{ marginBottom: 8 }}>
                      <div className="muted">{img.image_url} {img.uncertain ? "(UNCERTAIN)" : ""}</div>
                      <div>{img.description}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        <div style={{ display: "grid", gap: 16, alignContent: "start" }}>
          <div className="card">
            <h3>Ingestion & Daily Sync Status</h3>
            {statusData ? (
              <table>
                <tbody>
                  <tr><td>Active Articles</td><td>{String(statusData.active_articles)}</td></tr>
                  <tr><td>Total Chunks (Text + Image)</td><td>{String(statusData.total_chunks)}</td></tr>
                  <tr><td>Manifest Completed / Failed / Removed</td><td>{String(statusData.completed_urls)} / {String(statusData.failed_urls)} / {String(statusData.removed_urls)}</td></tr>
                </tbody>
              </table>
            ) : (
              <p className="muted">No status loaded.</p>
            )}
          </div>

          <div className="card">
            <h3>Human Expert Escalations ({escalations.length})</h3>
            {escalations.length === 0 ? (
              <p className="muted">No escalations yet. Ask an undocumented question to create one.</p>
            ) : (
              escalations.slice(0, 6).map((esc) => (
                <div key={esc.escalation_id} style={{ borderTop: "1px solid var(--border)", paddingTop: 10, marginTop: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <strong>{esc.escalation_id}</strong>
                    <span className={`badge ${esc.status === "resolved" ? "ok" : "warn"}`}>{esc.status}</span>
                  </div>
                  <div style={{ margin: "4px 0" }}>{esc.question}</div>
                  {esc.status === "open" ? (
                    <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                      <input
                        placeholder="Enter verified expert answer to index into memory..."
                        value={expertAnswer[esc.escalation_id] ?? ""}
                        onChange={(e) => setExpertAnswer((p) => ({ ...p, [esc.escalation_id]: e.target.value }))}
                      />
                      <button className="btn ok" onClick={() => resolveEsc(esc.escalation_id)}>
                        Resolve
                      </button>
                    </div>
                  ) : (
                    <div className="muted">Resolved by {esc.expert_name}: {esc.expert_answer}</div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
