import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { addedLines, removedLines } from "./diff.js";
import { headingSlugs, isTestPath } from "./agents.js";

const SEVERITY_ORDER = { high: 0, medium: 1, low: 2 };
const CODE_EXTS = new Set([
  ".py",
  ".js",
  ".jsx",
  ".ts",
  ".tsx",
  ".go",
  ".rb",
  ".java",
  ".php",
  ".rs",
]);
const DOC_EXTS = new Set([".md", ".mdx", ".rst"]);
const SKIP_DIRS = new Set([
  ".git",
  ".venv",
  "node_modules",
  "__pycache__",
  ".pytest_cache",
  "dist",
]);
const LANGUAGES = {
  ".py": "Python",
  ".ts": "TypeScript",
  ".tsx": "TypeScript",
  ".js": "JavaScript",
  ".jsx": "JavaScript",
  ".go": "Go",
  ".rs": "Rust",
  ".java": "Java",
  ".rb": "Ruby",
  ".php": "PHP",
  ".md": "Markdown",
};
const CONFIG_NAMES = new Set([
  "pyproject.toml",
  "package.json",
  "requirements.txt",
  ".eslintrc",
  "tsconfig.json",
]);
const MAX_WALK = 5000;

function extLower(p) {
  return path.posix.extname(p || "").toLowerCase();
}

function walkRepo(repo, dir = repo, out = []) {
  if (!fs.existsSync(dir) || out.length >= MAX_WALK) return out;
  let entries;
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const entry of entries) {
    if (out.length >= MAX_WALK) break;
    if (SKIP_DIRS.has(entry.name) || entry.name === ".env") continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkRepo(repo, full, out);
    } else if (entry.isFile()) {
      out.push(path.relative(repo, full).split(path.sep).join("/"));
    }
  }
  return out;
}

function tryGit(repo, args) {
  try {
    return execFileSync("git", args, {
      cwd: repo,
      encoding: "utf8",
      timeout: 5000,
      stdio: ["ignore", "pipe", "ignore"],
    });
  } catch {
    return null;
  }
}

export function analyzeRepository(repositoryPath) {
  const repo = path.resolve(repositoryPath || ".");
  let files = null;
  const topOut = tryGit(repo, ["rev-parse", "--show-toplevel"]);
  if (topOut) {
    const toplevel = path.resolve(topOut.trim());
    const pathspec =
      repo === toplevel
        ? "."
        : path.relative(toplevel, repo).split(path.sep).join("/");
    const tracked = tryGit(toplevel, ["ls-files", "-z", "--", pathspec]);
    const untracked = tryGit(toplevel, [
      "ls-files",
      "--others",
      "--exclude-standard",
      "-z",
      "--",
      pathspec,
    ]);
    if (tracked !== null && untracked !== null) {
      files = [
        ...new Set(
          `${tracked}\0${untracked}`
            .split("\0")
            .filter((item) => item && path.posix.basename(item) !== ".env")
        ),
      ];
    }
  }
  if (!files) files = walkRepo(repo);

  const branchOut = tryGit(repo, ["branch", "--show-current"]);
  const commitOut = tryGit(repo, ["rev-parse", "--short", "HEAD"]);
  const branch = branchOut && branchOut.trim() ? branchOut.trim() : "working-tree";
  const commit = commitOut && commitOut.trim() ? commitOut.trim() : null;

  const langSet = new Set();
  const names = new Set();
  const tests = [];
  const configs = [];
  for (const f of files) {
    const ext = extLower(f);
    if (LANGUAGES[ext]) langSet.add(LANGUAGES[ext]);
    const base = path.posix.basename(f);
    names.add(base);
    if (isTestPath(f)) tests.push(f);
    if (CONFIG_NAMES.has(base) || (base.startsWith(".env") && base !== ".env")) {
      configs.push(f);
    }
  }
  const frameworks = [];
  if (names.has("requirements.txt") || names.has("pyproject.toml")) {
    frameworks.push("Python");
  }
  if (names.has("package.json")) frameworks.push("Node.js");
  const ordered = [...files].sort();
  return {
    name: path.basename(repo),
    branch,
    commit,
    languages: [...langSet].sort(),
    frameworks,
    files: ordered,
    test_files: tests.sort(),
    config_files: configs.sort(),
    file_count: ordered.length,
    files_truncated: false,
  };
}

export function publicRepository(summary, limit) {
  return {
    ...summary,
    files: (summary.files || []).slice(0, limit),
    test_files: (summary.test_files || []).slice(0, limit),
    config_files: (summary.config_files || []).slice(0, limit),
    file_count: summary.file_count,
    files_truncated: summary.file_count > limit,
  };
}

export function verifyFindings(findings, change) {
  const cited = new Set();
  for (const line of addedLines(change.patch)) {
    cited.add(`${line.path}:${line.line}`);
  }
  for (const [filePath, line] of removedLines(change.patch)) {
    cited.add(`${filePath}:${line}`);
  }
  const kept = [];
  let dropped = 0;
  for (const finding of findings) {
    if (cited.has(`${finding.file}:${finding.line}`)) {
      kept.push(finding);
    } else {
      dropped += 1;
    }
  }
  return {
    kept,
    verification: {
      checked: findings.length,
      kept: kept.length,
      dropped,
    },
  };
}

export function planAgents(agents, change) {
  return agents.map((agent) => {
    const [selected, reason] = agent.assign(change);
    return { agent: agent.name, selected, reason };
  });
}

export function mergeFindings(findings) {
  const grouped = new Map();
  const order = [];
  for (const item of findings) {
    const key = `${item.file}:${item.line}:${item.title}`;
    const current = grouped.get(key);
    if (!current) {
      grouped.set(key, item);
      order.push(key);
      continue;
    }
    const names = [];
    for (const name of [current.agent, item.agent]) {
      for (const part of (name || "").split(", ")) {
        if (part && !names.includes(part)) names.push(part);
      }
    }
    const rep =
      SEVERITY_ORDER[item.severity] < SEVERITY_ORDER[current.severity]
        ? item
        : current;
    grouped.set(key, {
      ...rep,
      agent: names.join(", "),
      confidence: Math.max(current.confidence, item.confidence),
    });
  }
  return {
    findings: order.map((key) => grouped.get(key)),
    merged: findings.length - order.length,
  };
}

function joinNames(names) {
  if (names.length === 1) return names[0];
  if (names.length === 2) return `${names[0]} and ${names[1]}`;
  return `${names.slice(0, -1).join(", ")}, and ${names[names.length - 1]}`;
}

export function buildOrchestration(assignments, findings, merged) {
  const selected = assignments.filter((a) => a.selected).map((a) => a.agent);
  const skipped = assignments.filter((a) => !a.selected);
  const sentences = [
    selected.length
      ? `Ran ${joinNames(selected)} in parallel.`
      : "No specialist applied to this diff.",
  ];
  if (skipped.length) {
    const detail = skipped.map((a) => `${a.agent}: ${a.reason}`).join("; ");
    sentences.push(`Skipped ${detail}.`);
  }
  if (merged) {
    sentences.push(`Folded ${merged} duplicate findings that cited the same line.`);
  }
  const counts = new Map();
  for (const f of findings) {
    const k = `${f.file}:${f.line}`;
    counts.set(k, (counts.get(k) || 0) + 1);
  }
  const shared = [...counts.entries()]
    .filter(([, count]) => count > 1)
    .map(([k]) => k);
  if (shared.length) {
    sentences.push(`Specialists overlap on ${shared.slice(0, 4).join(", ")}.`);
  }
  return {
    strategy: "parallel specialists",
    assignments,
    summary: sentences.join(" "),
  };
}

export function calculateReadiness(
  findings,
  verification,
  errors,
  blockMergeOn = []
) {
  let score = 100;
  const reasons = [];
  for (const finding of findings) {
    const penalty = { high: 35, medium: 15, low: 5 }[finding.severity] || 0;
    score -= penalty;
    const cap =
      finding.severity.charAt(0).toUpperCase() + finding.severity.slice(1);
    reasons.push(`${cap} ${finding.category} finding: -${penalty}`);
  }
  if (verification && verification.dropped) {
    score -= Math.min(10, verification.dropped * 2);
    reasons.push(
      `${verification.dropped} unverified finding(s) removed: confidence reduced`
    );
  }
  if (errors && errors.length) {
    score -= Math.min(15, errors.length * 5);
    reasons.push(
      `${errors.length} review execution error(s): confidence reduced`
    );
  }
  score = Math.max(0, Math.min(100, score));
  const blockers = findings.filter((f) => blockMergeOn.includes(f.category));
  if (blockers.length) {
    const cats = [...new Set(blockers.map((f) => f.category))].sort().join(", ");
    reasons.push(`Repository policy blocks merge on: ${cats}`);
  }
  const status =
    findings.some((f) => f.severity === "high") || blockers.length
      ? "BLOCKED"
      : score >= 85 && !(errors && errors.length)
        ? "READY TO MERGE"
        : "NEEDS ATTENTION";
  if (!findings.length) {
    reasons.unshift("No actionable findings remain");
  }
  return { score, status, reasons };
}

export function attachCodeContext(repository, findings, radius = 2) {
  const root = path.resolve(repository);
  return findings.map((finding) => {
    const target = path.resolve(root, finding.file);
    const rel = path.relative(root, target);
    if (rel.startsWith("..") || path.isAbsolute(rel)) return finding;
    if (!fs.existsSync(target) || !fs.statSync(target).isFile()) return finding;
    try {
      const lines = fs.readFileSync(target, "utf8").split(/\r?\n/);
      const start = Math.max(0, finding.line - 1 - radius);
      const end = Math.min(lines.length, finding.line + radius);
      const context = [];
      for (let i = start; i < end; i += 1) {
        context.push(`${String(i + 1).padStart(5, " ")} | ${lines[i]}`);
      }
      return { ...finding, code_context: context.join("\n") };
    } catch {
      return finding;
    }
  });
}

const SYMBOL_RE =
  /^\s*(?:export\s+default\s+function|export\s+function|async\s+function|function|async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)/;

export function buildWalkthrough(change, findings, ignored, profile) {
  const added = addedLines(change.patch);
  const files = change.files.map((item) => {
    const names = [];
    for (const line of added) {
      if (line.path !== item.path) continue;
      const m = line.text.match(SYMBOL_RE);
      if (m && !names.includes(m[1])) names.push(m[1]);
    }
    const notes = names.length
      ? `Adds ${names.slice(0, 6).join(", ")}`
      : item.additions || item.deletions
        ? "Edits existing lines"
        : "No line changes";
    return {
      path: item.path,
      status: item.status,
      additions: item.additions,
      deletions: item.deletions,
      notes,
    };
  });
  const high = findings.filter((f) => f.severity === "high").length;
  const totalLines = change.additions + change.deletions;
  const effort =
    totalLines > 800 || high >= 3
      ? "large"
      : totalLines > 250 || high >= 1
        ? "medium"
        : totalLines > 40
          ? "small"
          : "trivial";
  let summary;
  if (!files.length) {
    summary =
      "No reviewed source changes. Lockfiles, generated files, and ignored paths were skipped.";
  } else {
    const fileWord = files.length === 1 ? "file" : "files";
    const highlighted = files.find((f) => f.notes.startsWith("Adds "));
    const detail = highlighted ? ` ${highlighted.notes}.` : "";
    summary = `This change touches ${files.length} ${fileWord} (+${change.additions}/-${change.deletions}). Estimated review effort is ${effort}.${detail}`;
  }
  const shown = files.slice(0, 8);
  let diagram = "";
  if (shown.length) {
    const nodes = shown.map(
      (item, idx) =>
        `  f${idx}["${path.posix.basename(item.path)} +${item.additions}/-${item.deletions}"]`
    );
    const links = [];
    for (let i = 0; i < shown.length - 1; i += 1) {
      links.push(`  f${i} --> f${i + 1}`);
    }
    diagram = `flowchart LR\n${[...nodes, ...links].join("\n")}`;
  }
  return {
    effort,
    summary,
    files,
    diagram,
    checks: [
      { label: "No high-severity findings", passed: high === 0 },
      {
        label: "Tests accompany changed source",
        passed: !findings.some((f) => f.category === "test"),
      },
      { label: "Generated and lock files skipped", passed: true },
    ],
    ignored,
    profile,
  };
}

export function buildImpactMap(repository, change) {
  const changed = change.files.map((item) => item.path);
  const tests = [];
  const edges = [];
  const riskAreas = [];
  const testFiles = repository.test_files || [];
  for (const filePath of changed) {
    if (isTestPath(filePath)) continue;
    const stem = path.posix
      .basename(filePath, path.posix.extname(filePath))
      .toLowerCase();
    for (const test of testFiles) {
      const testStem = path.posix
        .basename(test, path.posix.extname(test))
        .toLowerCase();
      if (testStem.includes(stem) || test.toLowerCase().includes(stem)) {
        tests.push(test);
        edges.push({ source: filePath, target: test, relation: "covered by" });
      }
    }
    const lower = filePath.toLowerCase();
    if (
      ["auth", "permission", "role", "token", "login"].some((t) =>
        lower.includes(t)
      )
    ) {
      riskAreas.push("authorization and identity");
    }
    if (
      ["api", "route", "view", "controller"].some((t) => lower.includes(t))
    ) {
      riskAreas.push("external API behavior");
    }
    if (
      ["db", "database", "query", "model"].some((t) => lower.includes(t))
    ) {
      riskAreas.push("data access and persistence");
    }
  }
  if (
    !tests.length &&
    changed.some((p) => [".py", ".js", ".ts", ".tsx"].includes(extLower(p)))
  ) {
    riskAreas.push("test coverage");
  }
  return {
    changed_files: changed,
    related_tests: [...new Set(tests)].sort(),
    risk_areas: [...new Set(riskAreas)].sort(),
    edges,
  };
}

const FAIL_CONCLUSIONS = new Set([
  "failure",
  "timed_out",
  "cancelled",
  "action_required",
  "startup_failure",
]);
const SKIP_CONCLUSIONS = new Set(["skipped", "neutral"]);
const NAMED_CI = {
  ".gitlab-ci.yml": "GitLab CI",
  Jenkinsfile: "Jenkins",
  ".circleci/config.yml": "CircleCI",
  "azure-pipelines.yml": "Azure Pipelines",
};
const DEFAULT_COVERAGE =
  "Coverage delta is unavailable. No coverage report was fetched.";

export function isCIPath(filePath) {
  const base = path.posix.basename(filePath);
  if (
    filePath.startsWith(".github/workflows/") &&
    (base.endsWith(".yml") || base.endsWith(".yaml"))
  ) {
    return true;
  }
  return filePath in NAMED_CI || base === "azure-pipelines.yml";
}

function parseWorkflow(text) {
  const triggers = [];
  const jobs = [];
  let section = "";
  let current = null;
  for (const raw of text.split(/\r?\n/)) {
    if (!raw.trim() || raw.trimStart().startsWith("#")) continue;
    const indent = raw.length - raw.trimStart().length;
    const stripped = raw.trim();
    const colon = stripped.indexOf(":");
    const key = colon === -1 ? stripped : stripped.slice(0, colon);
    const value = colon === -1 ? "" : stripped.slice(colon + 1);
    if (indent === 0) {
      section = key;
      current = null;
      if (key === "on" && value.trim()) {
        triggers.push(value.trim().replace(/^['"]|['"]$/g, ""));
      }
      continue;
    }
    if (section === "on" && indent === 2 && key && !stripped.startsWith("-")) {
      triggers.push(value.trim() ? `${key} (${value.trim()})` : key);
    }
    if (section !== "jobs") continue;
    if (indent === 2 && stripped.endsWith(":") && !key.includes(" ")) {
      current = { name: key, when: "", paths: [], collecting: false };
      jobs.push(current);
      continue;
    }
    if (!current) continue;
    if (key === "name" && value.trim() && !stripped.includes("paths")) {
      current.name = value.trim().replace(/^['"]|['"]$/g, "");
    } else if (key === "if" && value.trim()) {
      current.when = value.trim().replace(/^['"]|['"]$/g, "");
    } else if (stripped.startsWith("- ") && current.collecting) {
      current.paths.push(stripped.slice(2).replace(/^['"]|['"]$/g, ""));
    } else if (key === "paths") {
      current.collecting = true;
    } else if (!stripped.startsWith("-")) {
      current.collecting = false;
    }
  }
  return {
    trigger: triggers.join(", ") || "trigger not specified",
    jobs,
  };
}

function localCISources(repository) {
  const sources = {};
  const wfDir = path.join(repository, ".github", "workflows");
  const candidates = [];
  if (fs.existsSync(wfDir) && fs.statSync(wfDir).isDirectory()) {
    for (const name of fs.readdirSync(wfDir)) {
      if (name.endsWith(".yml") || name.endsWith(".yaml")) {
        candidates.push(path.join(wfDir, name));
      }
    }
  }
  for (const rel of Object.keys(NAMED_CI)) {
    candidates.push(path.join(repository, rel));
  }
  for (const full of candidates) {
    try {
      if (!fs.existsSync(full) || !fs.statSync(full).isFile()) continue;
      const rel = path.relative(repository, full).split(path.sep).join("/");
      sources[rel] = fs.readFileSync(full, "utf8");
    } catch {
      continue;
    }
  }
  return sources;
}

function outputLines(run) {
  const output = run?.output && typeof run.output === "object" ? run.output : {};
  const lines = [];
  for (const key of ["summary", "text", "title"]) {
    for (const raw of String(output[key] || "").split(/\r?\n/)) {
      const text = raw.trim();
      if (text && !lines.includes(text.slice(0, 240))) {
        lines.push(text.slice(0, 240));
      }
      if (lines.length >= 3) return lines;
    }
  }
  for (const note of run.annotations || []) {
    if (!note || typeof note !== "object") continue;
    const message = String(note.message || note.title || "").trim();
    if (!message) continue;
    const loc = note.path ? `${note.path}:${note.start_line || ""} ` : "";
    lines.push(`${loc}${message}`.slice(0, 240));
    if (lines.length >= 6) break;
  }
  return lines;
}

function untestedSource(change) {
  const sources = change.files.filter(
    (item) =>
      item.additions > 0 &&
      CODE_EXTS.has(extLower(item.path)) &&
      !isTestPath(item.path)
  );
  if (!sources.length) return false;
  return !change.files.some((item) => isTestPath(item.path));
}

export async function gatherCI(
  repository,
  change,
  snapshot,
  github,
  findings = []
) {
  const notes = [];
  let sources = {};
  let runs = [];
  let fetched = false;

  if (snapshot) {
    try {
      sources = await github.ciSources(snapshot);
    } catch (err) {
      notes.push(`CI configuration could not be read from GitHub: ${err.message}.`);
    }
    if (!Object.keys(sources).length && repository) {
      const local = localCISources(repository);
      if (Object.keys(local).length) {
        sources = local;
        notes.push(
          "GitHub workflow files were unavailable, so the local CI configuration was read instead."
        );
      }
    }
    try {
      runs = await github.commitChecks(snapshot);
      fetched = true;
      if (!runs.length) {
        notes.push("The commit was queried and has no check runs.");
      }
    } catch (err) {
      notes.push(
        `CI run status was not fetched: ${err.message}. No pass or fail was assumed.`
      );
    }
  } else {
    sources = repository ? localCISources(repository) : {};
    notes.push(
      "This review is not a GitHub commit, so no CI run was fetched. No pass or fail was assumed."
    );
  }

  if (!Object.keys(sources).length && !runs.length) {
    notes.push("No CI configuration file was found.");
  }

  if (runs.length) {
    const word = runs.length === 1 ? "check run" : "check runs";
    notes.push(`Read ${runs.length} ${word}.`);
  }

  const jobs = [];
  const seen = new Set();
  for (const run of runs) {
    const name = String(run.name || "check");
    seen.add(name.toLowerCase());
    const conclusion = String(run.conclusion || "");
    const status = String(run.status || "");
    let state = "unknown";
    if (FAIL_CONCLUSIONS.has(conclusion)) state = "failed";
    else if (conclusion === "success") state = "passed";
    else if (SKIP_CONCLUSIONS.has(conclusion)) state = "skipped";
    const snippet = outputLines(run).join(" ").slice(0, 700);
    const detail =
      state === "failed"
        ? snippet || "The check run failed. No annotation text was returned."
        : state === "skipped"
          ? snippet || "The check run was skipped."
          : state === "unknown"
            ? snippet ||
              `The check run status is ${status || "unknown"} and was not treated as passed.`
            : snippet || "The check run succeeded.";
    jobs.push({ name, status: state, detail });
  }
  const order = { failed: 0, unknown: 1, passed: 2, skipped: 3, configured: 4 };
  jobs.sort((a, b) => order[a.status] - order[b.status]);

  for (const [ciPath, text] of Object.entries(sources)) {
    if (!ciPath.startsWith(".github/workflows/")) {
      jobs.push({
        name: ciPath,
        status: "configured",
        detail: `${NAMED_CI[ciPath] || "CI file"} is present. Its live run was not parsed from this file.`,
      });
      continue;
    }
    const { trigger, jobs: configured } = parseWorkflow(text);
    for (const job of configured) {
      if (seen.has(job.name.toLowerCase())) continue;
      let detail = `Configured in ${ciPath} on ${trigger}.`;
      if (job.when) detail += ` Condition: ${job.when}.`;
      jobs.push({ name: job.name, status: "configured", detail });
    }
  }

  if (untestedSource(change)) {
    notes.push(
      "The diff adds source without a test file. A green pipeline would not show that this new logic is tested."
    );
  }

  let coverage = DEFAULT_COVERAGE;
  for (const run of runs) {
    const blob = outputLines(run).join(" ");
    const match = blob.match(/.{0,90}\bcover(?:age|ed)?\b.{0,90}/i);
    if (match) {
      coverage = `Quoted from ${run.name || "check"}: ${match[0].trim()}`;
      break;
    }
  }

  const failed = jobs.filter((j) => j.status === "failed");
  const blocking = findings.filter((f) => f.severity === "high");
  let verdict;
  let justification;
  if (failed.length) {
    verdict = "Request Changes";
    justification = `${failed.slice(0, 3).map((j) => j.name).join(", ")} failed. ${failed[0].detail}`;
  } else if (blocking.length) {
    verdict = "Request Changes";
    justification = `${blocking[0].title} at ${blocking[0].file}:${blocking[0].line}.`;
  } else if (!fetched) {
    verdict = "Comment";
    justification = "CI status was not available, so this is not an approval.";
  } else if (untestedSource(change)) {
    verdict = "Comment";
    justification =
      "Checks that ran did not fail, but the diff adds source without a test file.";
  } else if (!runs.length) {
    verdict = "Comment";
    justification =
      "The commit has no check runs, so a green build was not observed.";
  } else {
    verdict = "Approve";
    justification =
      "The check runs that completed succeeded, and this diff does not add untested source.";
  }

  return {
    ci: { available: fetched, note: notes.join(" "), jobs, coverage },
    verdict,
    justification,
  };
}

const LENS_STOP = new Set([
  "about", "after", "again", "being", "could", "every", "other", "should",
  "their", "there", "these", "those", "which", "would",
]);
const LENS_LINK_RE = /\[[^\]]*\]\((#[^)\s]+)\)/g;
const LENS_WORD_RE = /[A-Za-z][A-Za-z0-9_-]{4,}/g;

function diffLinesRaw(patch) {
  const added = [];
  const removed = [];
  let currentPath = "";
  for (const raw of (patch || "").split(/\r?\n/)) {
    if (raw.startsWith("+++ b/")) currentPath = raw.slice(6);
    else if (raw.startsWith("+") && !raw.startsWith("+++")) {
      added.push([currentPath, raw.slice(1)]);
    } else if (raw.startsWith("-") && !raw.startsWith("---")) {
      removed.push([currentPath, raw.slice(1)]);
    }
  }
  return { added, removed };
}

function quoteLines(lines) {
  const kept = [];
  let totalLen = 0;
  for (const [, line] of lines) {
    const text = line.trim();
    if (
      !text ||
      text.startsWith("|") ||
      text.startsWith("```") ||
      text.startsWith("<!--") ||
      /^[-| ]+$/.test(text)
    ) {
      continue;
    }
    kept.push(text);
    totalLen += text.length;
    if (totalLen > 280) break;
  }
  const quote = kept.join(" ").slice(0, 280).trim();
  return quote ? `“${quote}”` : "";
}

function docsOnly(change) {
  const exts = new Set(change.files.map((item) => extLower(item.path)));
  if (!exts.size) return false;
  for (const ext of exts) {
    if (!DOC_EXTS.has(ext)) return false;
  }
  return true;
}

function findLeftover(body, removed, added) {
  if (!body || !removed.length) return "";
  const addedBlob = added.map(([, l]) => l).join(" ").toLowerCase();
  const terms = [];
  for (const [, line] of removed) {
    for (const match of line.matchAll(LENS_WORD_RE)) {
      const word = match[0];
      if (
        LENS_STOP.has(word.toLowerCase()) ||
        addedBlob.includes(word.toLowerCase()) ||
        terms.includes(word)
      ) {
        continue;
      }
      terms.push(word);
    }
  }
  const addedSet = new Set(added.map(([, l]) => l.trim()));
  for (const raw of body.split(/\r?\n/)) {
    const text = raw.trim();
    if (!text || addedSet.has(text)) continue;
    for (const term of terms) {
      if (text.includes(term)) return text.slice(0, 180);
    }
  }
  return "";
}

function extractSymbols(added) {
  const names = [];
  for (const [, line] of added) {
    const m = line.match(SYMBOL_RE);
    if (m && !names.includes(m[1])) names.push(m[1]);
  }
  return names;
}

function findMissingAnchors(added, bodies) {
  const missing = [];
  const seen = new Set();
  for (const [filePath, line] of added) {
    const slugs = headingSlugs(bodies[filePath] || "");
    for (const match of line.matchAll(LENS_LINK_RE)) {
      const anchor = match[1];
      const slug = anchor.slice(1);
      if (slug && !slugs.has(slug) && !seen.has(anchor)) {
        seen.add(anchor);
        missing.push([anchor, filePath]);
      }
    }
  }
  return missing;
}

function findRelatedTests(repository, change) {
  if (!repository) return [];
  const stems = change.files
    .filter((item) => CODE_EXTS.has(extLower(item.path)) && !isTestPath(item.path))
    .map((item) =>
      path.posix.basename(item.path, path.posix.extname(item.path))
    );
  if (!stems.length) return [];
  const root = path.resolve(repository);
  const testsDir = path.join(root, "tests");
  if (!fs.existsSync(testsDir) || !fs.statSync(testsDir).isDirectory()) {
    return [];
  }
  const found = [];
  for (const rel of walkRepo(root, testsDir).sort()) {
    const full = path.join(root, rel);
    try {
      if (fs.statSync(full).size > 200_000) continue;
      const text = fs.readFileSync(full, "utf8");
      if (stems.some((stem) => text.includes(stem))) found.push(rel);
      if (found.length >= 4) break;
    } catch {
      continue;
    }
  }
  return found;
}

export function readLens(repository, change, brief) {
  const { added, removed } = diffLinesRaw(change.patch);
  const bodies = { ...(change.documents || {}) };
  if (repository) {
    const root = path.resolve(repository);
    for (const item of change.files.slice(0, 6)) {
      if (item.path in bodies) continue;
      const full = path.resolve(root, item.path);
      const rel = path.relative(root, full);
      if (rel.startsWith("..") || path.isAbsolute(rel)) continue;
      try {
        if (
          fs.existsSync(full) &&
          fs.statSync(full).isFile() &&
          fs.statSync(full).size <= 200_000
        ) {
          bodies[item.path] = fs.readFileSync(full, "utf8");
        }
      } catch {
        // ignore
      }
    }
  }
  const related = findRelatedTests(repository, change);
  const isDocs = docsOnly(change);
  let userChange;
  if (!change.files.length) {
    userChange = "The diff has no reviewed files.";
  } else if (isDocs) {
    const firstPath = change.files[0].path;
    const parts = [`Readers of \`${firstPath}\` see a documentation edit.`];
    const remQ = quoteLines(removed);
    const addQ = quoteLines(added);
    if (remQ) parts.push(`The previous wording said: ${remQ}`);
    if (addQ) parts.push(`The new wording says: ${addQ}`);
    const leftover = findLeftover(bodies[firstPath] || "", removed, added);
    if (leftover) parts.push(`The same file still says: ${leftover}`);
    userChange = parts.join(" ");
  } else {
    const names = extractSymbols(added);
    const detail = names.length ? ` It adds ${names.slice(0, 4).join(", ")}.` : "";
    const count = change.files.length;
    userChange = `This change edits ${count} ${count === 1 ? "file" : "files"} (+${change.additions}/-${change.deletions}).${detail}`;
  }

  const textBlob = added.map(([, l]) => l).join(" ").toLowerCase();
  const signals = [];
  const checks = [
    ["rdma", "RDMA or network transport"],
    ["nvlink", "NVLink or GPU transport"],
    ["kubernetes", "Kubernetes deployment"],
    ["auth", "Authentication or authorization"],
    ["token", "Authentication or authorization"],
    ["database", "Data or persistence behavior"],
    ["migration", "Data or persistence behavior"],
    ["endpoint", "API or user-facing behavior"],
    ["route", "API or user-facing behavior"],
  ];
  for (const [needle, label] of checks) {
    if (textBlob.includes(needle) && !signals.includes(label)) {
      signals.push(label);
    }
  }
  if (isDocs && !signals.includes("Documentation")) {
    signals.unshift("Documentation");
  }
  if (!signals.length) signals.push("Internal implementation behavior");

  const questions = [];
  const firstPath = change.files[0]?.path || "";
  if (findLeftover(bodies[firstPath] || "", removed, added)) {
    questions.push(
      "Does an unchanged section still describe the behavior this diff removed?"
    );
  }
  const missing = findMissingAnchors(added, bodies);
  if (missing.length) {
    questions.push(
      `Where should ${missing[0][0]} point, now that the heading is not in the file?`
    );
  }
  if (!isDocs && !change.files.some((f) => isTestPath(f.path))) {
    questions.push("What existing behavior proves this change is safe?");
  }
  if (!questions.length) {
    questions.push(
      "Does the new wording match the behavior the rest of the file describes?"
    );
  }

  let testGaps = [];
  if (change.files.length) {
    if (isDocs) {
      testGaps.push(
        "No application test covers this diff because it does not change executable source."
      );
      for (const [anchor, filePath] of missing.slice(0, 2)) {
        testGaps.push(
          `Retarget or add the heading for ${anchor}, linked from an added line in ${filePath}.`
        );
      }
      const docChecks = (brief?.ci?.jobs || [])
        .filter(
          (j) =>
            j.status !== "configured" &&
            /doc|link|lint|fern|lychee/i.test(j.name)
        )
        .map((j) => `${j.name} ${j.status}`)
        .slice(0, 4);
      if (docChecks.length) {
        testGaps.push(
          `Documentation checks already read for this commit: ${docChecks.join("; ")}.`
        );
      }
    } else if (related.length) {
      testGaps = [
        `Existing tests mention this code: ${related.slice(0, 3).join(", ")}.`,
      ];
    } else {
      const names = extractSymbols(added);
      const target = names[0] || path.posix.basename(change.files[0].path);
      testGaps = [
        `Add a regression test that fails if \`${target}\` loses the behavior in this diff.`,
      ];
    }
  }

  return {
    author: "Review lens",
    user_change: userChange,
    signals: signals.slice(0, 4),
    questions: questions.slice(0, 3),
    test_gaps: testGaps.slice(0, 4),
    related_tests: related,
  };
}
