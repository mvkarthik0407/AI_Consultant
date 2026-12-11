"use client";

import { useCallback, useEffect, useState } from "react";
import { SCOPE_URL, apiFetch } from "../../lib/api";

interface ProjectSummary {
  project_id: string;
  project_name: string;
  client_name: string;
  target_deadline: string | null;
  approved_baseline_version: number | null;
  latest_version: number;
  latest_status: string;
}

interface ProjectDetail {
  project: ProjectSummary;
  versions: Array<{
    version: number;
    status: string;
    approved_by: string | null;
    approved_at: string | null;
    requirements: Array<{
      req_id: string;
      title: string;
      status: string;
      existing_solution: string;
      source_quote: string;
      timestamp: string;
    }>;
    feasibility: Array<{ req_id: string; classification: string; summary: string; evidence_urls: string[] }>;
    estimates: {
      tasks: Array<{ task_id: string; req_id: string; task_name: string; category: string; low_hours: number; likely_hours: number; high_hours: number }>;
      total_low_hours: number;
      total_likely_hours: number;
      total_high_hours: number;
      estimated_cost_likely: number;
      currency: string;
    };
    proposal_markdown: string;
    change_report: {
      baseline_version: number;
      new_version: number;
      summary: string;
      hour_delta_likely: number;
      changes: Array<{ change_type: string; req_id: string; title: string; description: string; requires_extra_quote: boolean }>;
    } | null;
  }>;
}

export default function ScopePage() {
  const [samples, setSamples] = useState<Array<{ filename: string; content: string }>>([]);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedProj, setSelectedProj] = useState<ProjectDetail | null>(null);
  const [projectName, setProjectName] = useState("GreenLeaf Organic Directory");
  const [clientName, setClientName] = useState("GreenLeaf Organic");
  const [deadline, setDeadline] = useState("2026-12-15");
  const [transcript, setTranscript] = useState("");
  const [followupText, setFollowupText] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadData = useCallback(async () => {
    try {
      const [sRes, pRes] = await Promise.all([
        apiFetch<{ samples: Array<{ filename: string; content: string }> }>(`${SCOPE_URL}/transcripts/samples`),
        apiFetch<{ projects: ProjectSummary[] }>(`${SCOPE_URL}/projects`),
      ]);
      setSamples(sRes.samples);
      setProjects(pRes.projects);
      if (!transcript && sRes.samples.length > 0) {
        setTranscript(sRes.samples[0].content);
      }
      const fu = sRes.samples.find((s) => s.filename.includes("meeting_c"));
      if (!followupText && fu) setFollowupText(fu.content);
      setError("");
    } catch (e) {
      setError(`Meeting-to-Scope service unavailable (${e instanceof Error ? e.message : String(e)})`);
    }
  }, [transcript, followupText]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function openProject(pid: string) {
    const detail = await apiFetch<ProjectDetail>(`${SCOPE_URL}/projects/${pid}`);
    setSelectedProj(detail);
  }

  async function runInitial(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const detail = await apiFetch<ProjectDetail>(`${SCOPE_URL}/projects/process`, {
        method: "POST",
        body: JSON.stringify({
          project_name: projectName,
          client_name: clientName,
          target_deadline: deadline,
          transcript_text: transcript,
        }),
      });
      setSelectedProj(detail);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function approveLatest() {
    if (!selectedProj) return;
    setLoading(true);
    try {
      const latest = selectedProj.versions[0];
      const detail = await apiFetch<ProjectDetail>(`${SCOPE_URL}/projects/${selectedProj.project.project_id}/approve`, {
        method: "POST",
        body: JSON.stringify({
          version: latest.version,
          reviewer_name: "Principal Consultant",
          notes: "Approved via UI review",
        }),
      });
      setSelectedProj(detail);
      setNotice(`Version ${latest.version} approved and locked as baseline.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function runFollowup() {
    if (!selectedProj) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const detail = await apiFetch<ProjectDetail>(`${SCOPE_URL}/projects/${selectedProj.project.project_id}/followup`, {
        method: "POST",
        body: JSON.stringify({
          meeting_title: "Follow-up Meeting C",
          meeting_date: "2026-10-24",
          transcript_text: followupText,
          target_deadline: "2026-11-25",
        }),
      });
      setSelectedProj(detail);
      setNotice("Follow-up diff generated against approved baseline (pending human approval).");
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function testExportGate() {
    if (!selectedProj) return;
    setError("");
    setNotice("");
    try {
      const res = await apiFetch<{ version: number; approved_by: string }>(
        `${SCOPE_URL}/projects/${selectedProj.project.project_id}/export`,
      );
      setNotice(`Export allowed! Approved v${res.version} signed off by ${res.approved_by}.`);
    } catch (err) {
      setError(`Export blocked by human-approval gate: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  const latestVer = selectedProj?.versions[0] ?? null;

  return (
    <div>
      <h1>Screen 3 — Meeting to Scope, Estimates &amp; Change Diff</h1>
      {error && <div className="banner-err">{error}</div>}
      {notice && <div className="banner-warn">{notice}</div>}

      <div className="grid-2">
        <div className="card">
          <h2>Process Meeting Transcript</h2>
          <form onSubmit={runInitial} style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input value={projectName} onChange={(e) => setProjectName(e.target.value)} placeholder="Project Name" />
              <input value={clientName} onChange={(e) => setClientName(e.target.value)} placeholder="Client Name" />
              <input value={deadline} onChange={(e) => setDeadline(e.target.value)} placeholder="Target Date" style={{ maxWidth: 140 }} />
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {samples.map((s) => (
                <button
                  key={s.filename}
                  type="button"
                  className="btn"
                  onClick={() => {
                    setTranscript(s.content);
                    if (s.filename.includes("meeting_b")) {
                      setProjectName("ArtisanHome Checkout Upgrade");
                      setClientName("ArtisanHome");
                      setDeadline("2026-12-20");
                    } else if (s.filename.includes("meeting_a")) {
                      setProjectName("GreenLeaf Organic Directory");
                      setClientName("GreenLeaf Organic");
                      setDeadline("2026-12-15");
                    }
                  }}
                >
                  Load {s.filename}
                </button>
              ))}
            </div>
            <textarea rows={7} value={transcript} onChange={(e) => setTranscript(e.target.value)} />
            <button className="btn primary" type="submit" disabled={loading}>
              {loading ? "Running 5 Agents..." : "Analyze Transcript & Build Proposal"}
            </button>
          </form>
        </div>

        <div className="card">
          <h2>Projects &amp; Approval History ({projects.length})</h2>
          {projects.length === 0 ? (
            <p className="muted">Process Meeting A or Meeting B to create your first project.</p>
          ) : (
            <table>
              <thead>
                <tr><th>Project</th><th>Baseline</th><th>Latest</th><th></th></tr>
              </thead>
              <tbody>
                {projects.map((p) => (
                  <tr key={p.project_id}>
                    <td><strong>{p.project_name}</strong><div className="muted">{p.client_name}</div></td>
                    <td>{p.approved_baseline_version ? `v${p.approved_baseline_version}` : "None"}</td>
                    <td>v{p.latest_version} <span className={`badge ${p.latest_status === "approved" ? "ok" : "warn"}`}>{p.latest_status}</span></td>
                    <td><button className="btn" onClick={() => openProject(p.project_id)}>Open</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {selectedProj && latestVer && (
        <div style={{ display: "grid", gap: 18, marginTop: 20 }}>
          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
              <div>
                <h2 style={{ marginBottom: 4 }}>
                  {selectedProj.project.project_name} — Version {latestVer.version}
                </h2>
                <span className={`badge ${latestVer.status === "approved" ? "ok" : "warn"}`}>
                  {latestVer.status.toUpperCase()}
                </span>{" "}
                <span className="muted">
                  Baseline: {selectedProj.project.approved_baseline_version ? `v${selectedProj.project.approved_baseline_version}` : "Unapproved"}
                </span>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn ok" onClick={approveLatest} disabled={loading || latestVer.status === "approved"}>
                  Approve Version {latestVer.version}
                </button>
                <button className="btn" onClick={testExportGate}>Export Proposal (Tests Approval Gate)</button>
              </div>
            </div>

            {latestVer.change_report && (
              <div className="banner-warn" style={{ marginTop: 14 }}>
                <strong>Scope Diff vs Approved Baseline v{latestVer.change_report.baseline_version}:</strong>{" "}
                {latestVer.change_report.summary} (Likely Delta: {latestVer.change_report.hour_delta_likely >= 0 ? "+" : ""}
                {latestVer.change_report.hour_delta_likely}h)
                <ul>
                  {latestVer.change_report.changes.map((c, i) => (
                    <li key={i}>
                      <strong>[{c.requires_extra_quote ? "OUT OF SCOPE / EXTRA QUOTE" : c.change_type.toUpperCase()}]</strong>{" "}
                      {c.title}: {c.description}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <h3>Requirements &amp; Task 1 Product Feasibility</h3>
            <table>
              <thead>
                <tr><th>ID</th><th>Requirement</th><th>Feasibility (Task 1)</th><th>Transcript Quote</th></tr>
              </thead>
              <tbody>
                {latestVer.requirements.map((r) => (
                  <tr key={r.req_id}>
                    <td>{r.req_id}</td>
                    <td><strong>{r.title}</strong><div className="muted">{r.status}</div></td>
                    <td>
                      <span className={`badge ${r.existing_solution === "existing_configuration" ? "ok" : r.existing_solution === "needs_clarification" ? "err" : "warn"}`}>
                        {r.existing_solution}
                      </span>
                    </td>
                    <td className="muted">{r.timestamp} {r.source_quote}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <h3 style={{ marginTop: 18 }}>
              Task Estimates ({latestVer.estimates.total_low_hours}h / {latestVer.estimates.total_likely_hours}h / {latestVer.estimates.total_high_hours}h · Likely {latestVer.estimates.currency} {latestVer.estimates.estimated_cost_likely.toLocaleString()})
            </h3>
            <table>
              <thead>
                <tr><th>Task</th><th>Category</th><th>Low</th><th>Likely</th><th>High</th></tr>
              </thead>
              <tbody>
                {latestVer.estimates.tasks.map((t) => (
                  <tr key={t.task_id}>
                    <td>{t.task_name}</td>
                    <td>{t.category}</td>
                    <td>{t.low_hours}h</td>
                    <td>{t.likely_hours}h</td>
                    <td>{t.high_hours}h</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Apply Follow-Up Meeting (Compare Against Approved Baseline)</h3>
              <textarea rows={7} value={followupText} onChange={(e) => setFollowupText(e.target.value)} />
              <button className="btn primary" style={{ marginTop: 10 }} onClick={runFollowup} disabled={loading}>
                Run Follow-Up Scope Diff
              </button>
            </div>
            <div className="card">
              <h3>Proposal Preview (Markdown)</h3>
              <pre style={{ maxHeight: 360, overflowY: "auto" }}>{latestVer.proposal_markdown}</pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
