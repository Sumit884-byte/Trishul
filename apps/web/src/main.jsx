import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
  return data;
}

const initialForm = { repository_path: "", diff_source: "working", commit_range: "", pull_request: "" };
const toneFor = (value) => value === "high" ? "high" : value === "medium" ? "medium" : value === "low" ? "low" : "neutral";
function Mark() { return <div className="mark" aria-label="Trishul"><i /><i /><i /></div>; }
function Badge({ children, tone = "neutral" }) { return <span className={`badge ${tone}`}>{children}</span>; }

function App() {
  const [form, setForm] = useState(initialForm), [review, setReview] = useState(null), [session, setSession] = useState(null);
  const [busy, setBusy] = useState(false), [message, setMessage] = useState(""), [expanded, setExpanded] = useState(null);
  const update = (key) => (event) => setForm({ ...form, [key]: event.target.value });
  async function runReview(event) {
    event.preventDefault(); setBusy(true); setMessage(""); setSession(null);
    try { setReview(await api("/api/reviews", { method: "POST", body: JSON.stringify(form) })); } catch (error) { setMessage(error.message); } finally { setBusy(false); }
  }
  async function prepare(finding) {
    setBusy(true); setMessage("");
    try { setSession(await api("/api/fix-sessions", { method: "POST", body: JSON.stringify({ repository_path: form.repository_path || null, finding, review_id: "local-review" }) })); } catch (error) { setMessage(error.message); } finally { setBusy(false); }
  }
  async function sessionAction(action) {
    if (!session) return; setBusy(true); setMessage("");
    try { setSession(await api(`/api/fix-sessions/${session.session_id}/${action}`, { method: "POST" })); } catch (error) { setMessage(error.message); } finally { setBusy(false); }
  }
  const findings = review?.findings || [], readiness = review?.readiness, repository = review?.repository;
  return <div className="app-shell">
    <header className="topbar"><a className="brand" href="#top"><Mark /><span>trishul</span></a><div className="topbar-right"><span className="eyebrow">LOCAL REVIEW WORKSPACE</span><span className="status-dot" /><span className="muted">API connected</span></div></header>
    <main className="layout" id="top">
      <aside className="sidebar"><div className="intro"><p className="kicker">Code review, with receipts.</p><h1>See what changed.<br /><em>Know what ships.</em></h1><p className="intro-copy">A calm, repository-aware review for the work in front of you.</p></div>
        <form className="review-form" onSubmit={runReview}><div className="section-label"><span>01</span> Review source</div>
          <label>Repository path<input value={form.repository_path} onChange={update("repository_path")} placeholder="Defaults to this repository" /></label>
          <div className="form-row"><label>Diff<select value={form.diff_source} onChange={update("diff_source")}><option value="working">Working tree</option><option value="staged">Staged changes</option><option value="committed">Commit range</option></select></label><label>Range<input value={form.commit_range} onChange={update("commit_range")} placeholder="HEAD~1..HEAD" /></label></div>
          <label>Pull request URL <span className="optional">optional</span><input value={form.pull_request} onChange={update("pull_request")} placeholder="github.com/org/repo/pull/42" /></label>
          <button className="primary-button" disabled={busy}>{busy ? "Reviewing…" : "Run review"}<span>↗</span></button>
        </form><div className="sidebar-note"><span className="note-mark">✦</span><p>Every finding links back to an added line and explains the smallest useful fix.</p></div>
      </aside>
      <section className="content">{message && <div className="alert"><strong>Could not complete that.</strong> {message}</div>}
        <div className="content-head"><div><p className="kicker">Workspace overview</p><h2>{repository ? repository.name : "Ready when you are"}</h2>{repository && <p className="subline"><span className="branch">⌘</span> {repository.branch} <span className="slash">/</span> {review.change?.source}</p>}</div><div className="head-actions">{review && <Badge tone={review.status === "completed" ? "good" : "warn"}>{review.status}</Badge>}<button className="ghost-button" onClick={() => { setReview(null); setSession(null); }}>Clear</button></div></div>
        <div className="overview-grid"><section className={`readiness-card ${readiness?.status === "BLOCKED" ? "blocked" : ""}`}><div className="card-heading"><span>Merge readiness</span><span className="spark">◒</span></div><div className="score-row"><strong>{readiness ? readiness.score : "—"}</strong><div><span className="score-label">out of 100</span><Badge tone={readiness?.status === "READY TO MERGE" ? "good" : readiness ? "warn" : "neutral"}>{readiness?.status || "Awaiting review"}</Badge></div></div><div className="score-line"><span style={{ width: `${readiness?.score || 0}%` }} /></div>{readiness?.reasons?.length ? <ul className="reason-list">{readiness.reasons.slice(0, 2).map((reason) => <li key={reason}>{reason}</li>)}</ul> : <p className="empty-copy">Run a review to get an evidence-based signal.</p>}</section>
          <section className="stats-card"><div className="card-heading"><span>Change footprint</span><span className="spark">↗</span></div><div className="stat-grid"><div><strong>{review?.change?.files?.length ?? "—"}</strong><span>files changed</span></div><div><strong className="red-text">{review?.change?.additions ?? "—"}</strong><span>lines added</span></div><div><strong>{review?.change?.deletions ?? "—"}</strong><span>lines removed</span></div></div><div className="tags">{(review?.impact?.risk_areas || ["Risk map appears here"]).slice(0, 3).map((tag) => <Badge key={tag}>{tag}</Badge>)}</div></section></div>
        <div className="section-title"><div><p className="kicker">Findings</p><h3>{findings.length ? `${findings.length} things worth your attention` : "Your review will show up here"}</h3></div>{findings.length > 0 && <span className="muted">sorted by severity</span>}</div>
        <div className="findings-list">{findings.length ? findings.map((finding, index) => <FindingCard key={`${finding.file}-${finding.line}-${index}`} finding={finding} open={expanded === index} onToggle={() => setExpanded(expanded === index ? null : index)} onPrepare={() => prepare(finding)} />) : <div className="empty-panel"><div className="empty-illustration"><span>⌁</span><span>⌁</span><span>⌁</span></div><h3>No findings yet</h3><p>Point Trishul at a working tree, staged change, commit range, or pull request to start.</p></div>}</div>
        {review?.orchestration && <section className="activity"><div className="section-title"><div><p className="kicker">Behind the review</p><h3>Agent activity</h3></div><span className="muted">{review.orchestration.strategy}</span></div><div className="agent-row">{review.orchestration.assignments.map((agent) => <div className={`agent ${agent.selected ? "selected" : ""}`} key={agent.agent}><span className="agent-dot" />{agent.agent}</div>)}</div></section>}
        {session && <FixPanel session={session} busy={busy} onAction={sessionAction} />}
      </section>
    </main>
  </div>;
}

function FindingCard({ finding, open, onToggle, onPrepare }) {
  return <article className={`finding-card ${open ? "open" : ""}`}><button className="finding-summary" onClick={onToggle}><span className={`severity ${toneFor(finding.severity)}`} /><div className="finding-title"><div className="finding-meta"><Badge tone={toneFor(finding.severity)}>{finding.severity}</Badge><span>{finding.category}</span><span className="file-ref">{finding.file}:{finding.line}</span></div><h4>{finding.title}</h4><p>{finding.description}</p></div><span className="chevron">{open ? "−" : "+"}</span></button>{open && <div className="finding-detail"><div className="detail-grid"><div><span className="detail-label">Evidence</span><p>{finding.evidence}</p></div><div><span className="detail-label">Confidence</span><p>{Math.round(finding.confidence * 100)}% · {finding.agent || "Trishul checker"}</p></div></div>{finding.code_context && <pre className="code-context"><code>{finding.code_context}</code></pre>}<div className="finding-actions"><button className="secondary-button" onClick={onPrepare}>Prepare verified fix <span>→</span></button>{finding.suggested_fix && <span className="suggestion">Suggested: {finding.suggested_fix}</span>}</div></div>}</article>;
}

function FixPanel({ session, busy, onAction }) {
  const verified = ["verified", "re_reviewed", "ready_to_apply", "applied_to_worktree"].includes(session.status);
  return <section className="fix-panel"><div className="fix-head"><div><p className="kicker">Fix workspace</p><h3>{session.finding?.title || "Proposed fix"}</h3><p className="muted">Isolated workspace · {session.finding?.file}:{session.finding?.line}</p></div><Badge tone={verified ? "good" : session.status.includes("failed") ? "high" : "warn"}>{session.status.replaceAll("_", " ")}</Badge></div><div className="steps"><span className="done">1 <b>Prepare</b></span><span className={session.status !== "created" ? "done" : ""}>2 <b>Verify</b></span><span className={verified ? "done" : ""}>3 <b>Re-review</b></span><span>4 <b>Apply</b></span></div>{session.patch && <pre className="patch"><code>{session.patch}</code></pre>}{session.verification && <div className="verification"><strong>Verification</strong><span>{session.verification.status}</span><small>{session.verification.passed?.join(" · ") || "No checks passed"}</small></div>}<div className="fix-actions">{session.status === "created" && <button className="secondary-button" disabled={busy} onClick={() => onAction("approve")}>Approve & verify</button>}{["verified", "verification_failed"].includes(session.status) && <button className="secondary-button" disabled={busy} onClick={() => onAction("rereview")}>Re-run review</button>}{session.status === "ready_to_apply" && <button className="primary-button compact" disabled={busy} onClick={() => onAction("apply")}>Apply to worktree</button>}<button className="text-button" disabled={busy} onClick={() => onAction("discard")}>Discard</button></div></section>;
}

createRoot(document.getElementById("root")).render(<App />);
