import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import "./history.css";

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
  return data;
}

const initialForm = { repository_path: "", diff_source: "working", commit_range: "", pull_request: "" };
const toneFor = (value) => value === "high" ? "high" : value === "medium" ? "medium" : value === "low" ? "low" : "neutral";
function Mark() { return <img className="brand-mark" src="/logo.png" alt="" />; }
function Badge({ children, tone = "neutral" }) { return <span className={`badge ${tone}`}>{children}</span>; }
function ImpactPanel({ impact }) {
  if (!impact) return null;
  const edges = impact.edges || [];
  return <section className="impact-panel"><div className="section-title"><div><p className="kicker">Change map</p><h3>Blast radius</h3></div><span className="muted">what this change can touch</span></div><div className="impact-columns"><div><span className="impact-label">Changed files</span><div className="impact-list">{(impact.changed_files || []).slice(0, 6).map((file) => <span className="impact-file" key={file}>{file}</span>)}</div></div><div><span className="impact-label">Related tests</span><div className="impact-list">{impact.related_tests?.length ? impact.related_tests.slice(0, 6).map((file) => <span className="impact-file test" key={file}>{file}</span>) : <span className="impact-empty">No related tests detected</span>}</div></div><div><span className="impact-label">Risk areas</span><div className="tags">{impact.risk_areas?.length ? impact.risk_areas.map((area) => <Badge key={area}>{area}</Badge>) : <span className="impact-empty">No elevated areas</span>}</div></div></div>{edges.length > 0 && <div className="edge-map"><span className="impact-label">Affected relationships</span><div className="edge-flow">{edges.slice(0, 8).map((edge, index) => <div className="edge" key={`${edge.source}-${edge.target}-${index}`}><span>{edge.source}</span><b>→</b><span>{edge.target}</span><small>{edge.relation}</small></div>)}</div></div>}</section>;
}
function PreflightPanel({ review }) {
  if (!review) return null;
  const files = review.change?.files?.length || 0, additions = review.change?.additions || 0, findings = review.findings || [];
  const high = findings.filter((finding) => finding.severity === "high").length;
  const checks = review.walkthrough?.checks || [], passedChecks = checks.filter((check) => check.passed).length;
  const tooLarge = files > 8 || additions > 400;
  const ready = review.readiness?.status === "READY TO MERGE" && high === 0;
  const recommendation = tooLarge ? "Consider splitting this change" : ready ? "Good candidate for a PR" : "Resolve review blockers first";
  return <section className={`preflight-panel ${ready ? "ready" : "needs-work"}`}><div className="section-title"><div><p className="kicker">Before you open the PR</p><h3>PR preflight</h3></div><Badge tone={ready ? "good" : "warn"}>{ready ? "preflight passed" : "needs attention"}</Badge></div><p className="preflight-recommendation">{recommendation}</p><div className="preflight-grid"><div><strong>{files}</strong><span>files changed</span></div><div><strong>{additions}</strong><span>lines added</span></div><div><strong className={high ? "danger-text" : ""}>{high}</strong><span>high-risk findings</span></div><div><strong>{passedChecks}/{checks.length || "—"}</strong><span>checks passing</span></div></div><div className="preflight-checks"><span className={high === 0 ? "check-pass" : "check-fail"}>{high === 0 ? "✓" : "!"} No high-severity findings</span><span className={passedChecks === checks.length && checks.length > 0 ? "check-pass" : "check-neutral"}>{passedChecks === checks.length && checks.length > 0 ? "✓" : "○"} Repository checks detected</span><span className={!tooLarge ? "check-pass" : "check-fail"}>{!tooLarge ? "✓" : "!"} Change is reviewable</span></div>{tooLarge && <p className="preflight-tip">Try separating unrelated files or behavior changes into smaller commits before opening the PR.</p>}</section>;
}
function BehaviorPanel({ review }) {
  if (!review) return null;
  const lens = review.lens;
  const signals = lens?.signals?.length ? lens.signals : ["Internal implementation behavior"];
  const questions = lens?.questions?.length ? lens.questions : ["Does the new wording match the behavior the rest of the file describes?"];
  const summary = lens?.user_change || review.walkthrough?.summary || "The review found no behavior summary.";
  return <section className="behavior-panel"><div className="section-title"><div><p className="kicker">Behavior lens</p><h3>What changes for users?</h3></div><span className="muted">{lens ? "IBM Bob · repo and diff" : "signals, not assumptions"}</span></div><div className="behavior-grid"><div className="behavior-block"><span className="impact-label">Observed in this diff</span><p>{summary}</p><div className="behavior-tags">{signals.map((signal) => <Badge key={signal} tone="low">{signal}</Badge>)}</div></div><div className="behavior-block questions"><span className="impact-label">Confirm before merge</span>{questions.map((question) => <p key={question}><span>?</span>{question}</p>)}</div></div></section>;
}
function TestGapPanel({ review }) {
  if (!review) return null;
  const lens = review.lens;
  const relatedTests = lens?.related_tests || review.impact?.related_tests || [];
  const suggestions = lens?.test_gaps || [];
  const hasGap = suggestions.some((item) => !item.startsWith("Existing tests"));
  return <section className={`test-gap-panel ${hasGap ? "has-gap" : "covered"}`}><div className="section-title"><div><p className="kicker">Coverage lens</p><h3>Test gaps</h3></div><Badge tone={hasGap ? "warn" : "good"}>{hasGap ? "coverage needed" : "coverage detected"}</Badge></div><div className="test-gap-body"><div><p className="test-gap-intro">{lens ? "IBM Bob read the diff and the current file text." : "These suggestions describe the behavior a regression test should protect."}</p>{relatedTests.length > 0 && <div className="related-test-list">{relatedTests.slice(0, 4).map((test) => <span key={test}>✓ {test}</span>)}</div>}</div>{suggestions.length > 0 && <div className="suggested-tests"><span className="impact-label">Suggested regression tests</span>{suggestions.map((suggestion, index) => <div className="test-suggestion" key={`${suggestion}-${index}`}><b>{index + 1}</b><span>{suggestion}</span></div>)}</div>}</div></section>;
}
const CI_ORDER = ["failed", "unknown", "passed", "skipped", "configured"];
const CI_LABEL = { failed: "Failed", unknown: "Still running", passed: "Passed", skipped: "Skipped", configured: "Configured" };
function clipDetail(text) {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  return clean.length > 280 ? `${clean.slice(0, 277)}…` : clean;
}
function CIPanel({ brief }) {
  const [open, setOpen] = useState({ failed: true, unknown: true });
  if (!brief) return null;
  const tone = brief.verdict === "Approve" ? "good" : brief.verdict === "Request Changes" ? "high" : "warn";
  const jobs = brief.ci.jobs || [];
  const groups = CI_ORDER.map((status) => ({ status, jobs: jobs.filter((job) => job.status === status) })).filter((group) => group.jobs.length);
  const counts = groups.map((group) => `${group.jobs.length} ${CI_LABEL[group.status].toLowerCase()}`).join(" · ");
  return <section className="ci-panel"><div className="section-title"><div><p className="kicker">Before the diff</p><h3>CI/CD</h3></div><Badge tone={tone}>{brief.verdict}</Badge></div><p className="ci-note">{brief.ci.note}</p>{counts && <p className="ci-counts">{counts}</p>}{groups.length > 0 && <div className="ci-groups">{groups.map((group) => {
    const expanded = Boolean(open[group.status]);
    const names = group.jobs.map((job) => job.name).slice(0, 8).join(", ");
    return <div className={`ci-group ${group.status}`} key={group.status}><button className="ci-group-toggle" type="button" onClick={() => setOpen({ ...open, [group.status]: !expanded })}><span><b>{CI_LABEL[group.status]} ({group.jobs.length})</b>{!expanded && <small>{names}</small>}</span><span className="chevron">{expanded ? "−" : "+"}</span></button>{expanded && group.jobs.map((job, index) => <div className="ci-job" key={`${job.name}-${index}`}><strong>{job.name}</strong><p>{clipDetail(job.detail)}</p></div>)}</div>;
  })}</div>}<p className="ci-note">{brief.ci.coverage}</p><p className="ci-verdict">{brief.justification}</p></section>;
}
function downloadProof(review, session) {
  const readiness = review.readiness;
  const findings = review.findings || [];
  const lines = [
    `# Trishul review proof`, ``,
    `Generated: ${new Date().toISOString()}`, `Repository: ${review.repository?.name || "unknown"}`,
    `Branch: ${review.repository?.branch || "unknown"}`, `Commit: ${review.repository?.commit || "unknown"}`, `Source: ${review.change?.source || "unknown"}`, ``,
    `## CI/CD`, ``,
    `- Verdict: ${review.brief?.verdict || "not calculated"}`,
    `- ${review.brief?.justification || "No CI brief was attached."}`,
    `- ${review.brief?.ci?.note || "CI status was not read."}`,
    `- ${review.brief?.ci?.coverage || "Coverage delta was not read."}`,
    ...(review.brief?.ci?.jobs || []).map((job) => `- ${job.name}: ${job.status}. ${job.detail}`), ``,
    `## What changes for users`, ``,
    review.lens?.user_change || "IBM Bob did not attach a behavior summary.",
    ...(review.lens?.questions || []).map((question) => `- ${question}`), ``,
    `## Test gaps`, ``,
    ...(review.lens?.test_gaps || ["No test gap was attached."]).map((gap) => `- ${gap}`), ``,
    `## Merge readiness`, ``,
    `- Score: ${readiness?.score ?? "not calculated"}/100`, `- Status: ${readiness?.status || "not calculated"}`,
    ...(readiness?.reasons || []).map((reason) => `- Reason: ${reason}`), ``,
    `## Change footprint`, ``,
    `- Files changed: ${review.change?.files?.length || 0}`, `- Additions: ${review.change?.additions || 0}`, `- Deletions: ${review.change?.deletions || 0}`, ``,
    `## Findings (${findings.length})`, ``,
    ...(findings.flatMap((finding, index) => [`### ${index + 1}. ${finding.title}`, `- Severity: ${finding.severity}`, `- Category: ${finding.category}`, `- Location: ${finding.file}:${finding.line}`, `- Confidence: ${Math.round((finding.confidence || 0) * 100)}%`, `- Evidence: ${finding.evidence}`, ``])),
    `## Verification`, ``,
    session?.verification ? [`- Status: ${session.verification.status}`, `- Passed: ${(session.verification.passed || []).join(", ") || "None"}`, `- Failed: ${(session.verification.failed || []).join(", ") || "None"}`, `- Skipped: ${(session.verification.skipped || []).join(", ") || "None"}`] : [`No fix verification was run for this review.`],
    ``, `---`, `Generated by Trishul · evidence-driven code review`
  ].flat();
  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob); const link = document.createElement("a");
  link.href = url; link.download = `trishul-proof-${review.repository?.name || "review"}-${new Date().toISOString().slice(0, 10)}.md`; link.click(); URL.revokeObjectURL(url);
}

function App() {
  const [form, setForm] = useState(initialForm), [review, setReview] = useState(null), [session, setSession] = useState(null);
  const [history, setHistory] = useState(() => { try { return JSON.parse(localStorage.getItem("trishul.review-history") || "[]"); } catch { return []; } });
  const [busy, setBusy] = useState(false), [message, setMessage] = useState(""), [expanded, setExpanded] = useState(null), [promptKey, setPromptKey] = useState(null), [copied, setCopied] = useState(false);
  const update = (key) => (event) => setForm({ ...form, [key]: event.target.value });
  function routeSource(current) {
    let path = current.repository_path.trim();
    let pull = current.pull_request.trim();
    const pullInPath = path.match(/github\.com\/([^/\s]+)\/([^/\s#]+)\/pull\/(\d+)/i);
    if (pullInPath) {
      const repository = `https://github.com/${pullInPath[1]}/${pullInPath[2]}`;
      if (!pull) pull = `${repository}/pull/${pullInPath[3]}`;
      path = repository;
    }
    return { ...current, repository_path: path, pull_request: pull };
  }
  async function runReview(event) {
    event.preventDefault(); setBusy(true); setMessage(""); setSession(null); setPromptKey(null);
    const routed = routeSource(form);
    if (routed.repository_path !== form.repository_path || routed.pull_request !== form.pull_request) setForm(routed);
    try {
      const data = await api("/api/reviews", { method: "POST", body: JSON.stringify(routed) });
      setReview(data);
      const item = { id: `${Date.now()}`, createdAt: new Date().toISOString(), repository: data.repository?.name || "Repository", branch: data.repository?.branch || "unknown", score: data.readiness?.score ?? null, findings: data.findings?.length || 0, review: data };
      setHistory((previous) => { const next = [item, ...previous.filter((entry) => entry.repository !== item.repository || entry.branch !== item.branch)].slice(0, 6); localStorage.setItem("trishul.review-history", JSON.stringify(next)); return next; });
    } catch (error) { setMessage(error.message); } finally { setBusy(false); }
  }
  function remoteReview() {
    if (/github\.com\/[^/\s]+\/[^/\s#?]+/i.test(form.repository_path.trim())) return true;
    return /^[^/\s]+\/[^/\s#]+@\S+$/.test(review?.change?.source || "");
  }
  async function copyPrompt(text) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      return;
    } catch { /* The page can still copy through a selected field. */ }
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.left = "-9999px";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    if (ok) setCopied(true);
    else setMessage("Select the prompt and copy it.");
  }
  async function prepare(finding, index) {
    setMessage("");
    if (remoteReview()) {
      setSession(null);
      setCopied(false);
      setPromptKey(`${finding.file}:${finding.line}:${index}`);
      return;
    }
    if (!finding.suggestion) return;
    setPromptKey(null);
    setBusy(true);
    try { setSession(await api("/api/fix-sessions", { method: "POST", body: JSON.stringify({ repository_path: form.repository_path || null, finding, review_id: "local-review" }) })); } catch (error) { setMessage(error.message); } finally { setBusy(false); }
  }
  async function sessionAction(action) {
    if (!session) return; setBusy(true); setMessage("");
    try { setSession(await api(`/api/fix-sessions/${session.session_id}/${action}`, { method: "POST" })); } catch (error) { setMessage(error.message); } finally { setBusy(false); }
  }
  const findings = review?.findings || [], readiness = review?.readiness, repository = review?.repository;
  return <div className="app-shell">
    <header className="topbar"><a className="brand" href="#top"><Mark /><span>trishul</span></a></header>
    <main className="layout" id="top">
      <aside className="sidebar"><div className="intro"><p className="kicker">Code review, with receipts.</p><h1>See what changed.<br /><em>Know what ships.</em></h1><p className="intro-copy">A calm, repository-aware review for the work in front of you.</p></div>
        <form className="review-form" onSubmit={runReview}><div className="section-label"><span>01</span> Review source</div>
          <label>Repository path<input value={form.repository_path} onChange={update("repository_path")} placeholder="Local folder, or github.com/owner/repo" /></label>
          <div className="form-row"><label>Diff<select value={form.diff_source} onChange={update("diff_source")}><option value="working">Working tree</option><option value="staged">Staged changes</option><option value="committed">Commit range</option></select></label><label>Range<input value={form.commit_range} onChange={update("commit_range")} placeholder="HEAD~1..HEAD" /></label></div>
          <label>Pull request URL <span className="optional">optional</span><input value={form.pull_request} onChange={update("pull_request")} placeholder="github.com/org/repo/pull/42" /></label>
          <button className="primary-button" disabled={busy}>{busy ? "Reviewing…" : "Run review"}<span>↗</span></button>
          <div className="sidebar-note"><span className="note-mark">✦</span><p>Every finding links back to an added line and explains the smallest useful fix.</p></div>
        </form>
        {history.length > 0 && <section className="history"><div className="section-label"><span>02</span> Recent reviews</div>{history.map((entry) => <button className="history-item" key={entry.id} onClick={() => { setReview(entry.review); setSession(null); setPromptKey(null); setMessage(""); }}><span><strong>{entry.repository}</strong><small>{entry.branch} · {new Date(entry.createdAt).toLocaleDateString()}</small></span><span className="history-score">{entry.score ?? "—"}<small>{entry.findings} finding{entry.findings === 1 ? "" : "s"}</small></span></button>)}<button className="clear-history" onClick={() => { localStorage.removeItem("trishul.review-history"); setHistory([]); }}>Clear history</button></section>}
      </aside>
      <section className="content">{message && <div className="alert"><strong>Could not complete that.</strong> {message}</div>}
        <div className="content-head"><div><p className="kicker">Workspace overview</p><h2>{repository ? repository.name : "Ready when you are"}</h2>{repository && <p className="subline"><span className="branch">⌘</span> {repository.branch} <span className="slash">/</span> {review.change?.source}</p>}</div><div className="head-actions">{review && <Badge tone={review.status === "completed" ? "good" : "warn"}>{review.status}</Badge>}{review && <button className="proof-button" onClick={() => downloadProof(review, session)}>↓ Proof bundle</button>}<button className="ghost-button" onClick={() => { setReview(null); setSession(null); }}>Clear</button></div></div>
        <div className="overview-grid"><section className={`readiness-card ${readiness?.status === "BLOCKED" ? "blocked" : ""}`}><div className="card-heading"><span>Merge readiness</span><span className="spark">◒</span></div><div className="score-row"><strong>{readiness ? readiness.score : "—"}</strong><div><span className="score-label">out of 100</span><Badge tone={readiness?.status === "READY TO MERGE" ? "good" : readiness ? "warn" : "neutral"}>{readiness?.status || "Awaiting review"}</Badge></div></div><div className="score-line"><span style={{ width: `${readiness?.score || 0}%` }} /></div>{readiness?.reasons?.length ? <ul className="reason-list">{readiness.reasons.slice(0, 2).map((reason) => <li key={reason}>{reason}</li>)}</ul> : <p className="empty-copy">Run a review to get an evidence-based signal.</p>}</section>
          <section className="stats-card"><div className="card-heading"><span>Change footprint</span><span className="spark">↗</span></div><div className="stat-grid"><div><strong>{review?.change?.files?.length ?? "—"}</strong><span>files changed</span></div><div><strong className="red-text">{review?.change?.additions ?? "—"}</strong><span>lines added</span></div><div><strong>{review?.change?.deletions ?? "—"}</strong><span>lines removed</span></div></div><div className="tags">{(review?.impact?.risk_areas || ["Risk map appears here"]).slice(0, 3).map((tag) => <Badge key={tag}>{tag}</Badge>)}</div></section></div>
        <CIPanel brief={review?.brief} />
        <PreflightPanel review={review} />
        {review && <div className="lens-grid"><BehaviorPanel review={review} /><TestGapPanel review={review} /></div>}
        <ImpactPanel impact={review?.impact} />
        <div className="section-title"><div><p className="kicker">Findings</p><h3>{findings.length ? `${findings.length} things worth your attention` : "Your review will show up here"}</h3></div>{findings.length > 0 && <span className="muted">sorted by severity</span>}</div>
        <div className="findings-list">{findings.length ? findings.map((finding, index) => <FindingCard key={`${finding.file}-${finding.line}-${index}`} finding={finding} remote={remoteReview()} open={expanded === index} onToggle={() => setExpanded(expanded === index ? null : index)} onPrepare={() => prepare(finding, index)} prompt={promptKey === `${finding.file}:${finding.line}:${index}` ? fixPrompt(review, finding) : ""} copied={copied} onCopy={copyPrompt} />) : <div className="empty-panel"><div className="empty-illustration"><span>⌁</span><span>⌁</span><span>⌁</span></div><h3>No findings yet</h3><p>Point Trishul at a working tree, staged change, commit range, or pull request to start.</p></div>}</div>
        {review?.orchestration && <section className="activity"><div className="section-title"><div><p className="kicker">Behind the review</p><h3>Agent activity</h3></div><span className="muted">{review.orchestration.strategy}</span></div><div className="agent-row">{review.orchestration.assignments.map((agent) => <div className={`agent ${agent.selected ? "selected" : ""}`} key={agent.agent}><span className="agent-dot" />{agent.agent}</div>)}</div></section>}
        {session && <FixPanel session={session} busy={busy} onAction={sessionAction} />}
      </section>
    </main>
  </div>;
}

function fixPrompt(review, finding) {
  const where = review?.change?.source || finding.file;
  return [
    `Fix this finding in ${where}.`,
    "",
    `File: ${finding.file}:${finding.line}`,
    `Severity: ${finding.severity}`,
    `Title: ${finding.title}`,
    finding.description,
    finding.evidence ? `Evidence: ${finding.evidence}` : "",
    finding.suggested_fix ? `Suggested change: ${finding.suggested_fix}` : "",
    finding.suggestion ? `Replace that line with:\n${finding.suggestion}` : "",
    "",
    "Make the smallest change that fixes this. Leave unrelated code alone.",
  ].filter((line, index, lines) => line !== "" || lines[index - 1] !== "").join("\n");
}

function FindingCard({ finding, remote, open, onToggle, onPrepare, prompt, copied, onCopy }) {
  return <article className={`finding-card ${open ? "open" : ""}`}><button className="finding-summary" onClick={onToggle}><span className={`severity ${toneFor(finding.severity)}`} /><div className="finding-title"><div className="finding-meta"><Badge tone={toneFor(finding.severity)}>{finding.severity}</Badge><span>{finding.category}</span><span className="file-ref">{finding.file}:{finding.line}</span></div><h4>{finding.title}</h4><p>{finding.description}</p></div><span className="chevron">{open ? "−" : "+"}</span></button>{open && <div className="finding-detail"><div className="detail-grid"><div><span className="detail-label">Evidence</span><p>{finding.evidence}</p></div><div><span className="detail-label">Confidence</span><p>{Math.round(finding.confidence * 100)}% · {finding.agent || "Trishul checker"}</p></div></div>{finding.code_context && <pre className="code-context"><code>{finding.code_context}</code></pre>}<div className="finding-actions">{(remote || finding.suggestion) && <button className="secondary-button" onClick={onPrepare}>Prepare verified fix <span>→</span></button>}{finding.suggested_fix && <span className="suggestion">Suggested: {finding.suggested_fix}</span>}</div>{prompt && <div className="fix-prompt"><div className="fix-prompt-head"><span className="detail-label">Fix prompt</span><button className="text-button" type="button" onClick={() => onCopy(prompt)}>{copied ? "Copied" : "Copy"}</button></div><p className="fix-prompt-note">This repository is on GitHub, so the fix stays as a prompt you can hand to an editor.</p><pre><code>{prompt}</code></pre></div>}</div>}</article>;
}

function FixPanel({ session, busy, onAction }) {
  const verified = ["verified", "re_reviewed", "ready_to_apply", "applied_to_worktree"].includes(session.status);
  return <section className="fix-panel"><div className="fix-head"><div><p className="kicker">Fix workspace</p><h3>{session.finding?.title || "Proposed fix"}</h3><p className="muted">Isolated workspace · {session.finding?.file}:{session.finding?.line}</p></div><Badge tone={verified ? "good" : session.status.includes("failed") ? "high" : "warn"}>{session.status.replaceAll("_", " ")}</Badge></div><div className="steps"><span className="done">1 <b>Prepare</b></span><span className={session.status !== "created" ? "done" : ""}>2 <b>Verify</b></span><span className={verified ? "done" : ""}>3 <b>Re-review</b></span><span>4 <b>Apply</b></span></div>{session.patch && <pre className="patch"><code>{session.patch}</code></pre>}{session.verification && <div className="verification"><strong>Verification</strong><span>{session.verification.status}</span><small>{session.verification.passed?.join(" · ") || "No checks passed"}</small></div>}<div className="fix-actions">{session.status === "created" && <button className="secondary-button" disabled={busy} onClick={() => onAction("approve")}>Approve & verify</button>}{["verified", "verification_failed"].includes(session.status) && <button className="secondary-button" disabled={busy} onClick={() => onAction("rereview")}>Re-run review</button>}{session.status === "ready_to_apply" && <button className="primary-button compact" disabled={busy} onClick={() => onAction("apply")}>Apply to worktree</button>}<button className="text-button" disabled={busy} onClick={() => onAction("discard")}>Discard</button></div></section>;
}

createRoot(document.getElementById("root")).render(<App />);
