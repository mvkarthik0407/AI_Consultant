"use client";

import { useCallback, useEffect, useState } from "react";
import { INBOX_URL, apiFetch } from "../../lib/api";

interface EmailItem {
  email_id: string;
  split: string;
  sender_name: string;
  sender_email: string;
  subject: string;
  body: string;
  expected_category: string;
  latest_draft: {
    draft_id: string;
    predicted_category: string;
    urgency: string;
    risk_level: string;
    knowledge_status: string;
    retrieved_sources_json: string;
    generated_draft: string;
    structured_json: string;
    approval_outcome: string;
    final_sent_reply: string | null;
    prompt_version: string;
    kb_unavailable: number;
  } | null;
}

interface AutonomyRow {
  category: string;
  consecutive_unedited: number;
  total_reviewed: number;
  threshold: number;
  eligible_for_autonomy: boolean;
  autonomy_enabled: boolean;
  protected_always_human: boolean;
  last_reset_reason: string | null;
}

export default function InboxPage() {
  const [emails, setEmails] = useState<EmailItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [replyText, setReplyText] = useState("");
  const [reason, setReason] = useState("");
  const [autonomy, setAutonomy] = useState<AutonomyRow[]>([]);
  const [prompts, setPrompts] = useState<Array<{ version: string; description: string; is_active: number }>>([]);
  const [categoryFilter, setCategoryFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadAll = useCallback(async () => {
    try {
      const [emRes, auRes, prRes] = await Promise.all([
        apiFetch<{ emails: EmailItem[] }>(`${INBOX_URL}/emails`),
        apiFetch<{ categories: AutonomyRow[] }>(`${INBOX_URL}/autonomy`),
        apiFetch<{ prompts: Array<{ version: string; description: string; is_active: number }> }>(`${INBOX_URL}/prompts`),
      ]);
      setEmails(emRes.emails);
      setAutonomy(auRes.categories);
      setPrompts(prRes.prompts);
      if (!selectedId && emRes.emails.length > 0) {
        setSelectedId(emRes.emails[0].email_id);
        setReplyText(emRes.emails[0].latest_draft?.generated_draft ?? "");
      }
      setError("");
    } catch (e) {
      setError(`Inbox service unavailable (${e instanceof Error ? e.message : String(e)})`);
    }
  }, [selectedId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const selected = emails.find((e) => e.email_id === selectedId) ?? null;

  async function processOne(emailId: string) {
    setLoading(true);
    setNotice("");
    setError("");
    try {
      const res = await apiFetch<{ draft: NonNullable<EmailItem["latest_draft"]>; kbUnavailable: boolean }>(
        `${INBOX_URL}/emails/${emailId}/process`,
        { method: "POST", body: JSON.stringify({}) },
      );
      setReplyText(res.draft.generated_draft);
      if (res.kbUnavailable) {
        setNotice("Knowledge Brain was unavailable — generated safe holding draft for human verification.");
      }
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  async function reviewDraft(action: "approve" | "edit" | "reject" | "escalate") {
    if (!selected?.latest_draft) return;
    setLoading(true);
    setNotice("");
    try {
      const res = await apiFetch<{ draft: { approval_outcome: string }; autonomy: AutonomyRow }>(
        `${INBOX_URL}/emails/${selected.email_id}/review`,
        {
          method: "POST",
          body: JSON.stringify({
            draft_id: selected.latest_draft.draft_id,
            action,
            final_reply: replyText,
            correction_reason: reason,
            reviewer_name: "Support Lead",
            idempotency_key: `ui_${selected.latest_draft.draft_id}_${action}_${Date.now()}`,
          }),
        },
      );
      setNotice(
        `Recorded '${res.draft.approval_outcome}' for ${selected.email_id}. ` +
          `Category '${res.autonomy.category}' consecutive unedited: ${res.autonomy.consecutive_unedited}/${res.autonomy.threshold}.`,
      );
      setReason("");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  async function switchPrompt(version: string) {
    await apiFetch(`${INBOX_URL}/prompts/activate`, {
      method: "POST",
      body: JSON.stringify({ version }),
    });
    await loadAll();
  }

  const visibleEmails = categoryFilter
    ? emails.filter((e) => e.expected_category === categoryFilter)
    : emails;

  const sources: Array<{ title: string; url: string }> = selected?.latest_draft
    ? JSON.parse(selected.latest_draft.retrieved_sources_json || "[]")
    : [];
  const structured: { policy_warnings?: string[]; suggested_next_action?: string } = selected?.latest_draft
    ? JSON.parse(selected.latest_draft.structured_json || "{}")
    : {};

  return (
    <div>
      <h1>Screen 2 — Inbox Agent & 20-Approval Autonomy Tracker</h1>
      {error && <div className="banner-err">{error}</div>}
      {notice && <div className="banner-warn">{notice}</div>}

      <div className="grid-2" style={{ gridTemplateColumns: "360px 1fr" }}>
        <div className="card" style={{ maxHeight: "76vh", overflowY: "auto" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
            <strong>Queue ({visibleEmails.length})</strong>
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              style={{ maxWidth: 170 }}
            >
              <option value="">All Categories</option>
              <option value="how_to">how_to</option>
              <option value="troubleshooting">troubleshooting</option>
              <option value="project_request">project_request</option>
              <option value="refund_cancellation">refund_cancellation</option>
              <option value="complaint">complaint</option>
              <option value="quote_request">quote_request</option>
              <option value="follow_up">follow_up</option>
            </select>
          </div>
          {visibleEmails.map((em) => (
            <div
              key={em.email_id}
              onClick={() => {
                setSelectedId(em.email_id);
                setReplyText(em.latest_draft?.final_sent_reply ?? em.latest_draft?.generated_draft ?? "");
              }}
              style={{
                cursor: "pointer",
                padding: 10,
                borderRadius: 8,
                marginBottom: 8,
                border: `1px solid ${em.email_id === selectedId ? "var(--accent)" : "var(--border)"}`,
                background: em.email_id === selectedId ? "var(--surface-2)" : "transparent",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                <span className="muted">{em.email_id} ({em.split})</span>
                <span className="badge">{em.latest_draft?.approval_outcome ?? "new"}</span>
              </div>
              <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>{em.subject}</div>
              <div className="muted">{em.sender_name} · {em.expected_category}</div>
            </div>
          ))}
        </div>

        <div style={{ display: "grid", gap: 16, alignContent: "start" }}>
          {selected && (
            <div className="card">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <h2 style={{ marginBottom: 4 }}>{selected.subject}</h2>
                  <div className="muted">From: {selected.sender_name} &lt;{selected.sender_email}&gt;</div>
                </div>
                <button className="btn primary" onClick={() => processOne(selected.email_id)} disabled={loading}>
                  {loading ? "Processing..." : "Generate Draft via Task 1"}
                </button>
              </div>
              <pre style={{ marginTop: 12 }}>{selected.body}</pre>

              {selected.latest_draft && (
                <div style={{ marginTop: 16 }}>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
                    <span className="badge">Category: {selected.latest_draft.predicted_category}</span>
                    <span className={`badge ${selected.latest_draft.risk_level === "high" ? "err" : "ok"}`}>
                      Risk: {selected.latest_draft.risk_level}
                    </span>
                    <span className="badge">KB: {selected.latest_draft.knowledge_status}</span>
                    <span className="badge">Prompt: {selected.latest_draft.prompt_version}</span>
                  </div>

                  {structured.policy_warnings && structured.policy_warnings.length > 0 && (
                    <div className="banner-warn">
                      <strong>Safety Guardrails:</strong> {structured.policy_warnings.join(" | ")}
                    </div>
                  )}

                  {sources.length > 0 && (
                    <div style={{ marginBottom: 10 }}>
                      <strong className="muted">Retrieved Evidence:</strong>{" "}
                      {sources.map((s) => (
                        <a key={s.url} href={s.url} target="_blank" rel="noreferrer" style={{ marginRight: 10 }}>
                          {s.title}
                        </a>
                      ))}
                    </div>
                  )}

                  <label className="muted">Draft Reply (editing changes approval outcome and resets 20-count):</label>
                  <textarea rows={7} value={replyText} onChange={(e) => setReplyText(e.target.value)} style={{ marginTop: 6 }} />

                  <input
                    placeholder="Optional correction reason (recorded in feedback history)..."
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    style={{ marginTop: 8 }}
                  />

                  <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
                    <button className="btn ok" onClick={() => reviewDraft("approve")} disabled={loading}>Approve &amp; Send</button>
                    <button className="btn primary" onClick={() => reviewDraft("edit")} disabled={loading}>Save Edit &amp; Send</button>
                    <button className="btn err" onClick={() => reviewDraft("reject")} disabled={loading}>Reject &amp; Replace</button>
                    <button className="btn" onClick={() => reviewDraft("escalate")} disabled={loading}>Escalate to Expert</button>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>20-Consecutive-Approval Autonomy Rule</h3>
              <div style={{ display: "flex", gap: 6 }}>
                {prompts.map((p) => (
                  <button
                    key={p.version}
                    className={`btn ${p.is_active ? "primary" : ""}`}
                    onClick={() => switchPrompt(p.version)}
                    title={p.description}
                  >
                    Prompt {p.version} {p.is_active ? "(Active)" : ""}
                  </button>
                ))}
              </div>
            </div>
            <table>
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Consecutive Unedited</th>
                  <th>Reviewed</th>
                  <th>Policy</th>
                  <th>Last Reset</th>
                </tr>
              </thead>
              <tbody>
                {autonomy.map((a) => (
                  <tr key={a.category}>
                    <td>{a.category}</td>
                    <td>{a.consecutive_unedited} / {a.threshold}</td>
                    <td>{a.total_reviewed}</td>
                    <td>
                      {a.protected_always_human ? (
                        <span className="badge err">ALWAYS HUMAN</span>
                      ) : a.eligible_for_autonomy ? (
                        <span className="badge ok">ELIGIBLE</span>
                      ) : (
                        <span className="badge">REVIEW</span>
                      )}
                    </td>
                    <td className="muted">{a.last_reset_reason ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
