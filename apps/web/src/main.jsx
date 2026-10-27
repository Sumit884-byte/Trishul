import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import bundledAssistantUsage from "./assistant-usage.json";
import "./styles.css";
import "./history.css";

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
  return data;
}

const initialForm = { repository_path: "", diff_source: "working", commit_range: "", pull_request: "", model_mode: "" };
const toneFor = (value) => value === "high" ? "high" : value === "medium" ? "medium" : value === "low" ? "low" : "neutral";
const findingKey = (finding) => `${finding.file}:${finding.line}:${finding.title}`;
function Mark() { return <img className="brand-mark" src="/logo.png" alt="" />; }
function Badge({ children, tone = "neutral" }) { return <span className={`badge ${tone}`}>{children}</span>; }
function parseAssistantUsage(text, fileName) {
  if (fileName.toLowerCase().endsWith(".csv")) {
    const rows = text.trim().split(/\r?\n/).filter(Boolean).map((line) => line.split(",").map((value) => value.trim().replace(/^"|"$/g, "")));
    const headers = rows.shift() || [];
    return rows.map((row) => Object.fromEntries(headers.map((header, index) => [header, row[index] || ""])));
  }
  const parsed = JSON.parse(text);
  return Array.isArray(parsed) ? parsed : parsed.sessions || parsed.tasks || [];
}
function AssistantImpactPanel({ usage, onImport, onClear }) {
  const inputRef = React.useRef(null);
  const totalCredits = usage.reduce((sum, item) => sum + Number(item.credits ?? item.coins ?? 0), 0);
  const repositories = [...new Set(usage.map((item) => item.repository || item.repo).filter(Boolean))];
  const members = [...new Set(usage.map((item) => item.member || item.author).filter(Boolean))];
  const features = [...new Set(usage.flatMap((item) => Array.isArray(item.features) ? item.features : String(item.features || "").split(";")))].filter(Boolean);
  const resolved = usage.reduce((sum, item) => sum + Number(item.resolved_findings ?? item.resolved ?? 0), 0);
  const helpful = usage.filter((item) => String(item.helpful || item.outcome || "").toLowerCase().match(/yes|helpful|success|resolved|complete/)).length;
  const categoryCounts = {};
  usage.forEach((item) => String(item.finding_categories || item.categories || "").split(/[;,|]/).map((value) => value.trim().toLowerCase()).filter(Boolean).forEach((category) => { categoryCounts[category] = (categoryCounts[category] || 0) + 1; }));
  const sortedCategories = Object.entries(categoryCounts).sort((a, b) => b[1] - a[1]);
  async function importFile(event) { const file = event.target.files?.[0]; if (!file) return; try { onImport(parseAssistantUsage(await file.text(), file.name)); } catch { onImport(null, "Could not read that file. Use the documented JSON or CSV format."); } event.target.value = ""; }
  return <section className="assistant-panel"><div className="section-title"><div><p className="kicker">Coding assistant evidence</p><h3>Assistant Impact</h3></div><div className="assistant-actions"><button className="proof-button" onClick={() => inputRef.current?.click()}>↑ Import usage</button>{usage.length > 0 && <button className="ghost-button" onClick={onClear}>Clear</button>}<input ref={inputRef} type="file" accept=".json,.csv,application/json,text/csv" hidden onChange={importFile} /></div></div>{usage.length === 0 ? <div className="assistant-empty"><div className="assistant-emblem">AI</div><div><h4>No assistant usage imported</h4><p>Import exported coding-assistant task summaries to calculate real credit usage and impact. Trishul never invents credit or outcome numbers.</p><small>Supported: JSON or CSV · see <code>docs/assistant-usage-schema.md</code></small></div></div> : <><div className="assistant-kpis"><div><strong>{totalCredits.toFixed(3)}</strong><span>credits used</span></div><div><strong>{usage.length}</strong><span>assistant tasks</span></div><div><strong>{repositories.length}</strong><span>repositories</span></div><div><strong>{resolved}</strong><span>findings resolved</span></div><div><strong>{usage.length ? Math.round((helpful / usage.length) * 100) : 0}%</strong><span>helpful outcomes</span></div></div><div className="assistant-detail-grid"><div><span className="impact-label">Usage by repository</span>{repositories.length ? repositories.map((repo) => <div className="assistant-bar-row" key={repo}><span>{repo}</span><b>{usage.filter((item) => (item.repository || item.repo) === repo).reduce((sum, item) => sum + Number(item.credits ?? item.coins ?? 0), 0).toFixed(3)}</b></div>) : <p className="impact-empty">No repository values provided.</p>}</div><div><span className="impact-label">Finding categories helped</span>{sortedCategories.length ? sortedCategories.slice(0, 8).map(([category, count]) => <div className="assistant-bar-row" key={category}><span>{category}</span><b>{count}</b></div>) : <p className="impact-empty">Categories were not visible in the supplied screenshots.</p>}</div><div><span className="impact-label">Assisted capabilities</span><div className="tags">{features.length ? features.slice(0, 12).map((feature) => <Badge tone="low" key={feature}>{feature}</Badge>) : <span className="impact-empty">No feature labels provided.</span>}</div><p className="assistant-members">{members.length ? `Contributors: ${members.join(", ")}` : "Contributor names were not included."}</p></div></div></>}</section>;
}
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
  return <section className="behavior-panel"><div className="section-title"><div><p className="kicker">Behavior lens</p><h3>What changes for users?</h3></div><span className="muted">{lens ? "Review lens · repo and diff" : "signals, not assumptions"}</span></div><div className="behavior-grid"><div className="behavior-block"><span className="impact-label">Observed in this diff</span><p>{summary}</p><div className="behavior-tags">{signals.map((signal) => <Badge key={signal} tone="low">{signal}</Badge>)}</div></div><div className="behavior-block questions"><span className="impact-label">Confirm before merge</span>{questions.map((question) => <p key={question}><span>?</span>{question}</p>)}</div></div></section>;
}
function TestGapPanel({ review }) {
  if (!review) return null;
  const lens = review.lens;
  const relatedTests = lens?.related_tests || review.impact?.related_tests || [];
  const suggestions = lens?.test_gaps || [];
  const hasGap = suggestions.some((item) => !item.startsWith("Existing tests"));
  return <section className={`test-gap-panel ${hasGap ? "has-gap" : "covered"}`}><div className="section-title"><div><p className="kicker">Coverage lens</p><h3>Test gaps</h3></div><Badge tone={hasGap ? "warn" : "good"}>{hasGap ? "coverage needed" : "coverage detected"}</Badge></div><div className="test-gap-body"><div><p className="test-gap-intro">{lens ? "The review lens read the diff and the current file text." : "These suggestions describe the behavior a regression test should protect."}</p>{relatedTests.length > 0 && <div className="related-test-list">{relatedTests.slice(0, 4).map((test) => <span key={test}>✓ {test}</span>)}</div>}</div>{suggestions.length > 0 && <div className="suggested-tests"><span className="impact-label">Suggested regression tests</span>{suggestions.map((suggestion, index) => <div className="test-suggestion" key={`${suggestion}-${index}`}><b>{index + 1}</b><span>{suggestion}</span></div>)}</div>}</div></section>;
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
function SecurityPathPanel({ review }) {
  if (!review) return null;
  const securityFindings = (review.findings || []).filter((finding) => finding.category === "security");
  const changed = (review.change?.files || []).map((file) => file.path || "");
  const securityFiles = changed.filter((file) => /auth|login|permission|role|token|security|api|route|request|user/i.test(file));
  const relevant = securityFindings[0];
  const entry = relevant ? `${relevant.file}:${relevant.line}` : securityFiles[0] || "No security-sensitive entry point detected";
  const boundary = relevant ? (relevant.title.toLowerCase().includes("auth") ? "Authentication / authorization boundary" : "Input validation boundary") : "Repository security boundary";
  const operation = relevant ? relevant.evidence : securityFiles.length ? "Security-sensitive file changed; inspect data flow and access checks." : "No verified security path was reported for this change.";
  const outcome = relevant?.suggested_fix || (relevant ? "Human review required before merge" : "No security blocker detected");
  return <section className={`security-panel ${relevant ? "has-risk" : "clear"}`}><div className="section-title"><div><p className="kicker">Security lens</p><h3>Threat path</h3></div><Badge tone={relevant ? "high" : "good"}>{relevant ? `${securityFindings.length} security finding${securityFindings.length === 1 ? "" : "s"}` : "no verified blocker"}</Badge></div><p className="security-intro">{relevant ? "This is the shortest evidence path Trishul found from an exposed entry point to a sensitive operation." : "Trishul found no verified security finding in the changed lines. Review the highlighted surface before merging."}</p><div className="threat-flow"><div className="threat-node"><span>01 · Entry point</span><strong>{entry}</strong><small>Changed surface</small></div><b>→</b><div className="threat-node"><span>02 · Boundary</span><strong>{boundary}</strong><small>Where access or input is checked</small></div><b>→</b><div className="threat-node"><span>03 · Operation</span><strong>{operation}</strong><small>Evidence from the review</small></div><b>→</b><div className="threat-node outcome"><span>04 · Outcome</span><strong>{outcome}</strong><small>What should happen next</small></div></div></section>;
}
function DisagreementPanel({ review }) {
  if (!review?.orchestration) return null;
  const findings = review.findings || [];
  const assignments = review.orchestration.assignments || [];
  const counts = new Map(assignments.map((item) => [item.agent, 0]));
  findings.forEach((finding) => counts.set(finding.agent || "Unassigned", (counts.get(finding.agent || "Unassigned") || 0) + 1));
  const byFile = new Map();
  findings.forEach((finding) => { const agents = byFile.get(finding.file) || new Set(); agents.add(finding.agent || "Unassigned"); byFile.set(finding.file, agents); });
  const disagreements = [...byFile.entries()].filter(([, agents]) => agents.size > 1);
  const hasDisagreement = disagreements.length > 0 || new Set(findings.map((finding) => finding.category)).size > 1;
  return <section className="disagreement-panel"><div className="section-title"><div><p className="kicker">Multi-agent view</p><h3>Where signals disagree</h3></div><Badge tone={hasDisagreement ? "warn" : "good"}>{hasDisagreement ? "human review useful" : "signals aligned"}</Badge></div><p className="disagreement-intro">{hasDisagreement ? "Different agents found different signals. Compare their evidence before deciding what belongs in the PR." : "The selected agents did not produce conflicting signals in this review."}</p><div className="agent-signal-row">{assignments.filter((item) => item.selected).map((agent) => <div className="agent-signal" key={agent.agent}><span className="agent-dot" /><strong>{agent.agent}</strong><b>{counts.get(agent.agent) || 0}</b><small>{agent.reason}</small></div>)}</div>{disagreements.length > 0 && <div className="disagreement-list"><span className="impact-label">Conflicting files</span>{disagreements.slice(0, 5).map(([file, agents]) => <div className="disagreement-item" key={file}><strong>{file}</strong><span>{[...agents].join(" · ")}</span></div>)}</div>}</section>;
}
function PolicyPanel({ review }) {
  const policy = review?.policy;
  if (!policy) return null;
  return <section className="policy-panel"><div className="section-title"><div><p className="kicker">Repository constitution</p><h3>Active review policy</h3></div><Badge tone="low">{policy.profile} profile</Badge></div><div className="policy-grid"><div><span className="impact-label">Block merge on</span><div className="tags">{policy.block_merge_on?.length ? policy.block_merge_on.map((item) => <Badge tone="high" key={item}>{item}</Badge>) : <span className="impact-empty">No category blockers</span>}</div></div><div><span className="impact-label">Critical paths</span><div className="policy-items">{policy.critical_paths?.length ? policy.critical_paths.map((item) => <code key={item}>{item}</code>) : <span className="impact-empty">No critical paths configured</span>}</div></div><div><span className="impact-label">Ignored patterns</span><div className="policy-items"><span>{policy.ignored_patterns?.length || 0} patterns active</span><small>Generated and dependency files can stay out of the signal.</small></div></div></div></section>;
}
function HistoryDeltaPanel({ review, baseline }) {
  if (!review || !baseline) return null;
  const key = (finding) => `${finding.file}:${finding.line}:${finding.title}`;
  const current = new Set((review.findings || []).map(key)), previous = new Set((baseline.findings || []).map(key));
  const resolved = [...previous].filter((item) => !current.has(item)), added = [...current].filter((item) => !previous.has(item)), unchanged = [...current].filter((item) => previous.has(item));
  const scoreChange = (review.readiness?.score ?? 0) - (baseline.readiness?.score ?? 0);
  return <section className="history-delta"><div className="section-title"><div><p className="kicker">Review history</p><h3>What changed since last run?</h3></div><span className="muted">same repository · previous run</span></div><div className="delta-grid"><div><strong className="delta-good">{resolved.length}</strong><span>resolved</span></div><div><strong className="delta-bad">{added.length}</strong><span>new findings</span></div><div><strong>{unchanged.length}</strong><span>unchanged</span></div><div><strong className={scoreChange >= 0 ? "delta-good" : "delta-bad"}>{scoreChange > 0 ? "+" : ""}{scoreChange}</strong><span>readiness change</span></div></div><p className="delta-summary">Previous score: {baseline.readiness?.score ?? "—"}/100 · Current score: {review.readiness?.score ?? "—"}/100</p></section>;
}
function CompatibilityPanel({ review }) {
  if (!review) return null;
  const files = review.change?.files || [];
  const paths = files.map((file) => file.path || "");
  const checks = [];
  if (paths.some((path) => /package\.json|requirements|pyproject|poetry|pom\.xml|go\.mod|cargo\.toml/i.test(path))) checks.push({ label: "Dependency compatibility", detail: "Review version changes, lockfile alignment, and transitive breaking changes.", tone: "warn" });
  if (paths.some((path) => /api|route|endpoint|schema|openapi|graphql|serializer|controller/i.test(path))) checks.push({ label: "API compatibility", detail: "Check existing clients, response fields, status codes, and backwards-compatible defaults.", tone: "warn" });
  if (paths.some((path) => /migration|database|schema|model/i.test(path))) checks.push({ label: "Data compatibility", detail: "Confirm upgrade order, rollback safety, and compatibility with the previous application version.", tone: "warn" });
  const removed = files.filter((file) => file.status === "deleted" || file.status === "renamed");
  if (removed.length) checks.push({ label: "Removed surface", detail: `${removed.length} deleted or renamed file${removed.length === 1 ? "" : "s"} may affect imports or consumers.`, tone: "high" });
  if (!checks.length) checks.push({ label: "No compatibility surface detected", detail: "No dependency, API, data, or removed-file signals were found in this change.", tone: "good" });
  return <section className="compat-panel"><div className="section-title"><div><p className="kicker">Compatibility lens</p><h3>What could break downstream?</h3></div><span className="muted">contract-aware checks</span></div><div className="compat-list">{checks.map((check) => <div className="compat-item" key={check.label}><span className={`compat-icon ${check.tone}`}>{check.tone === "good" ? "✓" : "!"}</span><div><strong>{check.label}</strong><p>{check.detail}</p></div></div>)}</div></section>;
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
    review.lens?.user_change || "The review lens did not attach a behavior summary.",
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
  const [form, setForm] = useState(initialForm), [review, setReview] = useState(null), [session, setSession] = useState(null), [baseline, setBaseline] = useState(null);
  const [history, setHistory] = useState(() => { try { return JSON.parse(localStorage.getItem("trishul.review-history") || "[]"); } catch { return []; } });
  const [darkMode, setDarkMode] = useState(() => { try { return localStorage.getItem("trishul.theme") === "dark"; } catch { return false; } });
  const [busy, setBusy] = useState(false), [message, setMessage] = useState(""), [expanded, setExpanded] = useState(null);
  const [promptKey, setPromptKey] = useState(null), [copied, setCopied] = useState(false);
  const [feedback, setFeedback] = useState(() => { try { return JSON.parse(localStorage.getItem("trishul.finding-feedback") || "{}"); } catch { return {}; } });
  const [assistantUsage, setAssistantUsage] = useState(() => { try { const saved = localStorage.getItem("trishul.assistant-usage"); const parsed = saved ? JSON.parse(saved) : []; return parsed.length ? parsed : bundledAssistantUsage; } catch { return bundledAssistantUsage; } });
  const update = (key) => (event) => setForm({ ...form, [key]: event.target.value });
  function importAssistantUsage(rows, error) { if (error) { setMessage(error); return; } setAssistantUsage(rows); localStorage.setItem("trishul.assistant-usage", JSON.stringify(rows)); }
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
    const hosted = /(^|\.)vercel\.app$/i.test(window.location.hostname);
    if (hosted && !routed.repository_path && !routed.pull_request) {
      setMessage("Hosted reviews need a public GitHub repository URL or pull-request URL. A working tree exists only on your local machine.");
      setBusy(false);
      return;
    }
    if (routed.repository_path !== form.repository_path || routed.pull_request !== form.pull_request) setForm(routed);
    try {
      const data = await api("/api/reviews", { method: "POST", body: JSON.stringify({ ...routed, model_mode: routed.model_mode || null }) });
      setReview(data);
      if (data.status === "failed" && data.errors?.length) setMessage(data.errors.join(" "));
      setBaseline(history.find((entry) => entry.repository === (data.repository?.name || "Repository") && entry.branch === (data.repository?.branch || "unknown"))?.review || null);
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
  function recordFeedback(finding, status) {
    const key = findingKey(finding);
    setFeedback((previous) => { const next = { ...previous, [key]: { status, updatedAt: new Date().toISOString() } }; localStorage.setItem("trishul.finding-feedback", JSON.stringify(next)); return next; });
  }
  const findings = review?.findings || [], readiness = review?.readiness, repository = review?.repository;
  return <div className={`app-shell ${darkMode ? "dark" : ""}`}>
    <header className="topbar"><a className="brand" href="#top"><Mark /><span>trishul</span></a><div className="topbar-right"><span className="eyebrow">LOCAL REVIEW WORKSPACE</span><span className="status-dot" /><span className="muted">API connected</span><button className="theme-toggle" onClick={() => { const next = !darkMode; setDarkMode(next); try { localStorage.setItem("trishul.theme", next ? "dark" : "light"); } catch {} }} aria-label="Toggle dark mode">{darkMode ? "☀ Light" : "◐ Dark"}</button></div></header>
    <main className="layout" id="top">
      <aside className="sidebar"><div className="intro"><p className="kicker">Code review, with receipts.</p><h1>See what changed.<br /><em>Know what ships.</em></h1><p className="intro-copy">A calm, repository-aware review for the work in front of you.</p></div>
        <form className="review-form" onSubmit={runReview}><div className="section-label"><span>01</span> Review source</div>
          <label>Repository path<input value={form.repository_path} onChange={update("repository_path")} placeholder="Local folder, or github.com/owner/repo" /></label>
          <div className="form-row"><label>Diff<select value={form.diff_source} onChange={update("diff_source")}><option value="working">Working tree</option><option value="staged">Staged changes</option><option value="committed">Commit range</option></select></label><label>Range<input value={form.commit_range} onChange={update("commit_range")} placeholder="HEAD~1..HEAD" /></label></div>
          <label>Pull request URL <span className="optional">optional</span><input value={form.pull_request} onChange={update("pull_request")} placeholder="github.com/org/repo/pull/42" /></label>
          <RuntimePanel mode={form.model_mode} onMode={(value) => setForm((current) => ({ ...current, model_mode: value }))} />
          <button className="primary-button" disabled={busy}>{busy ? "Reviewing…" : "Run review"}<span>↗</span></button>
          <div className="sidebar-note"><span className="note-mark">✦</span><p>Every finding links back to an added line and explains the smallest useful fix.</p></div>
        </form>
        {history.length > 0 && <section className="history"><div className="section-label"><span>02</span> Recent reviews</div>{history.map((entry) => <button className="history-item" key={entry.id} onClick={() => { setReview(entry.review); setBaseline(null); setSession(null); setPromptKey(null); setMessage(""); }}><span><strong>{entry.repository}</strong><small>{entry.branch} · {new Date(entry.createdAt).toLocaleDateString()}</small></span><span className="history-score">{entry.score ?? "—"}<small>{entry.findings} finding{entry.findings === 1 ? "" : "s"}</small></span></button>)}<button className="clear-history" onClick={() => { localStorage.removeItem("trishul.review-history"); setHistory([]); setBaseline(null); }}>Clear history</button></section>}
      </aside>
      <section className="content">{message && <div className="alert"><strong>Could not complete that.</strong> {message}</div>}
        <AssistantImpactPanel usage={assistantUsage} onImport={importAssistantUsage} onClear={() => { setAssistantUsage([]); localStorage.removeItem("trishul.assistant-usage"); }} />
        <div className="content-head"><div><p className="kicker">Workspace overview</p><h2>{repository ? repository.name : "Ready when you are"}</h2>{repository && <p className="subline"><span className="branch">⌘</span> {repository.branch} <span className="slash">/</span> {review.change?.source}</p>}</div><div className="head-actions">{review?.model && <Badge tone="low">{review.model.model}{review.model.mode === "nemotron" ? " · nemotron" : ""}</Badge>}{review && <Badge tone={review.status === "completed" ? "good" : "warn"}>{review.status}</Badge>}{review && <button className="proof-button" onClick={() => downloadProof(review, session)}>↓ Proof bundle</button>}<button className="ghost-button" onClick={() => { setReview(null); setSession(null); setBaseline(null); setPromptKey(null); }}>Clear</button></div></div>
        <div className="overview-grid"><section className={`readiness-card ${readiness?.status === "BLOCKED" ? "blocked" : ""}`}><div className="card-heading"><span>Merge readiness</span><span className="spark">◒</span></div><div className="score-row"><strong>{readiness ? readiness.score : "—"}</strong><div><span className="score-label">out of 100</span><Badge tone={readiness?.status === "READY TO MERGE" ? "good" : readiness ? "warn" : "neutral"}>{readiness?.status || "Awaiting review"}</Badge></div></div><div className="score-line"><span style={{ width: `${readiness?.score || 0}%` }} /></div>{readiness?.reasons?.length ? <ul className="reason-list">{readiness.reasons.slice(0, 2).map((reason) => <li key={reason}>{reason}</li>)}</ul> : <p className="empty-copy">Run a review to get an evidence-based signal.</p>}</section>
          <section className="stats-card"><div className="card-heading"><span>Change footprint</span><span className="spark">↗</span></div><div className="stat-grid"><div><strong>{review?.change?.files?.length ?? "—"}</strong><span>files changed</span></div><div><strong className="red-text">{review?.change?.additions ?? "—"}</strong><span>lines added</span></div><div><strong>{review?.change?.deletions ?? "—"}</strong><span>lines removed</span></div></div><div className="tags">{(review?.impact?.risk_areas || ["Risk map appears here"]).slice(0, 3).map((tag) => <Badge key={tag}>{tag}</Badge>)}</div></section></div>
        <CIPanel brief={review?.brief} />
        <PreflightPanel review={review} />
        {review && <div className="lens-grid"><BehaviorPanel review={review} /><TestGapPanel review={review} /></div>}
        <SecurityPathPanel review={review} />
        <DisagreementPanel review={review} />
        <PolicyPanel review={review} />
        <HistoryDeltaPanel review={review} baseline={baseline} />
        <CompatibilityPanel review={review} />
        <ImpactPanel impact={review?.impact} />
        <div className="section-title"><div><p className="kicker">Findings</p><h3>{findings.length ? `${findings.length} things worth your attention` : "Your review will show up here"}</h3></div>{findings.length > 0 && <span className="muted">sorted by severity</span>}</div>
        <div className="findings-list">{findings.length ? findings.map((finding, index) => <FindingCard key={`${finding.file}-${finding.line}-${index}`} finding={finding} remote={remoteReview()} feedback={feedback[findingKey(finding)]} open={expanded === index} onToggle={() => setExpanded(expanded === index ? null : index)} onPrepare={() => prepare(finding, index)} onFeedback={(status) => recordFeedback(finding, status)} prompt={promptKey === `${finding.file}:${finding.line}:${index}` ? fixPrompt(review, finding) : ""} copied={copied} onCopy={copyPrompt} />) : <div className="empty-panel"><div className="empty-illustration"><span>⌁</span><span>⌁</span><span>⌁</span></div><h3>No findings yet</h3><p>Point Trishul at a working tree, staged change, commit range, or pull request to start.</p></div>}</div>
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

function EvidencePanel({ evidence }) {
  const rows = evidence.rows || [], columns = evidence.columns || [];
  const status = evidence.error ? "query failed" : rows.length ? `${rows.length} matching row${rows.length === 1 ? "" : "s"}` : "no earlier match";
  return <div className="evidence-panel"><div className="evidence-head"><span className="detail-label">{evidence.engine} evidence{evidence.cwe_id ? ` · CWE-${evidence.cwe_id}` : ""}</span><Badge tone={evidence.error ? "warn" : rows.length ? "low" : "good"}>{status}</Badge></div><div className="evidence-grid"><div><span className="evidence-caption">SQL sent to {evidence.engine}</span><pre className="evidence-sql"><code>{evidence.sql}</code></pre></div><div><span className="evidence-caption">Rows returned</span>{evidence.error ? <p className="evidence-error">{evidence.error}</p> : rows.length ? <div className="evidence-table"><table><thead><tr>{columns.map((column) => <th key={column}>{column}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell === null ? "—" : String(cell)}</td>)}</tr>)}</tbody></table></div> : <p className="evidence-empty">No earlier review reported this weakness. This is its first appearance in the history.</p>}</div></div></div>;
}

function RuntimePanel({ mode, onMode }) {
  const [status, setStatus] = useState(null), [token, setToken] = useState(""), [error, setError] = useState(""), [saving, setSaving] = useState(false);
  async function refresh(nextMode = mode) { try { setStatus(await api(`/api/meterless/status${nextMode ? `?mode=${nextMode}` : ""}`)); } catch { setStatus(null); } }
  useEffect(() => { refresh(); }, []);
  if (!status?.active) return null;
  async function saveToken(event) { event.preventDefault(); setSaving(true); setError(""); try { const next = await api("/api/meterless/token", { method: "POST", body: JSON.stringify({ token }) }); setStatus(next); if (next.state === "unauthorized") setError(next.detail || "The runtime rejected that token."); else setToken(""); } catch (failure) { setError(failure.message); } finally { setSaving(false); } }
  const tone = status.state === "online" ? "good" : status.state === "unauthorized" ? "warn" : "high";
  return <div className="runtime-panel"><div className="runtime-head"><span className="detail-label">Meterless runtime</span><Badge tone={tone}>{status.state}</Badge></div><label>Model routing<select value={mode || status.mode} onChange={(event) => { onMode(event.target.value); refresh(event.target.value); }}><option value="auto">Auto · first served model</option><option value="nemotron">Nemotron</option></select></label><p className="runtime-model">{status.model ? <>Model <code>{status.model}</code></> : status.detail || "No model chosen yet."}</p>{status.state === "unauthorized" && <div className="runtime-token"><input type="password" value={token} onChange={(event) => setToken(event.target.value)} placeholder="Paste the runtime proxy token" aria-label="Meterless token" /><button className="secondary-button" type="button" onClick={saveToken} disabled={saving || !token.trim()}>{saving ? "Checking…" : "Use token"}</button></div>}{error && <p className="runtime-error">{error}</p>}<small className="runtime-url">{status.base_url}</small></div>;
}

function FindingCard({ finding, remote, feedback, open, onToggle, onPrepare, onFeedback, prompt, copied, onCopy }) {
  return <article className={`finding-card ${open ? "open" : ""}`}><button className="finding-summary" onClick={onToggle}><span className={`severity ${toneFor(finding.severity)}`} /><div className="finding-title"><div className="finding-meta"><Badge tone={toneFor(finding.severity)}>{finding.severity}</Badge><span>{finding.category}</span>{feedback && <Badge tone="low">{feedback.status.replaceAll("_", " ")}</Badge>}<span className="file-ref">{finding.file}:{finding.line}</span></div><h4>{finding.title}</h4><p>{finding.description}</p></div><span className="chevron">{open ? "−" : "+"}</span></button>{open && <div className="finding-detail"><div className="detail-grid"><div><span className="detail-label">Evidence</span><p>{finding.evidence}</p></div><div><span className="detail-label">Confidence</span><p>{Math.round(finding.confidence * 100)}% · {finding.agent || "Trishul checker"}</p></div></div>{finding.code_context && <pre className="code-context"><code>{finding.code_context}</code></pre>}{finding.evidence_query && <EvidencePanel evidence={finding.evidence_query} />}<div className="finding-actions">{(remote || finding.suggestion) && <button className="secondary-button" onClick={onPrepare}>Prepare verified fix <span>→</span></button>}{finding.suggested_fix && <span className="suggestion">Suggested: {finding.suggested_fix}</span>}</div>{prompt && <div className="fix-prompt"><div className="fix-prompt-head"><span className="detail-label">Fix prompt</span><button className="text-button" type="button" onClick={() => onCopy(prompt)}>{copied ? "Copied" : "Copy"}</button></div><p className="fix-prompt-note">This repository is on GitHub, so the fix stays as a prompt you can hand to an editor.</p><pre><code>{prompt}</code></pre></div>}<div className="feedback-row"><span>Was this useful?</span>{["valid", "false_positive", "accepted_risk", "duplicate", "fixed_externally"].map((status) => <button className={feedback?.status === status ? "feedback active" : "feedback"} key={status} onClick={() => onFeedback(status)}>{status.replaceAll("_", " ")}</button>)}</div></div>}</article>;
}

function FixPanel({ session, busy, onAction }) {
  const verified = ["verified", "re_reviewed", "ready_to_apply", "applied_to_worktree"].includes(session.status);
  return <section className="fix-panel"><div className="fix-head"><div><p className="kicker">Fix workspace</p><h3>{session.finding?.title || "Proposed fix"}</h3><p className="muted">Isolated workspace · {session.finding?.file}:{session.finding?.line}</p></div><Badge tone={verified ? "good" : session.status.includes("failed") ? "high" : "warn"}>{session.status.replaceAll("_", " ")}</Badge></div><div className="steps"><span className="done">1 <b>Prepare</b></span><span className={session.status !== "created" ? "done" : ""}>2 <b>Verify</b></span><span className={verified ? "done" : ""}>3 <b>Re-review</b></span><span>4 <b>Apply</b></span></div>{session.patch && <pre className="patch"><code>{session.patch}</code></pre>}{session.verification && <div className="verification"><strong>Verification</strong><span>{session.verification.status}</span><small>{session.verification.passed?.join(" · ") || "No checks passed"}</small></div>}<div className="fix-actions">{session.status === "created" && <button className="secondary-button" disabled={busy} onClick={() => onAction("approve")}>Approve & verify</button>}{["verified", "verification_failed"].includes(session.status) && <button className="secondary-button" disabled={busy} onClick={() => onAction("rereview")}>Re-run review</button>}{session.status === "ready_to_apply" && <button className="primary-button compact" disabled={busy} onClick={() => onAction("apply")}>Apply to worktree</button>}<button className="text-button" disabled={busy} onClick={() => onAction("discard")}>Discard</button></div></section>;
}

createRoot(document.getElementById("root")).render(<App />);
