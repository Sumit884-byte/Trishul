import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

export class DiffError extends Error {
  constructor(message) {
    super(message);
    this.name = "DiffError";
  }
}

const RANGE_RE =
  /^[A-Za-z0-9_./^~:@{}+-]+(?:\.{2,3}[A-Za-z0-9_./^~:@{}+-]+)?$/;
const HUNK_RE = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/;
const MAX_PATCH = 200_000;
const MAX_UNTRACKED_BYTES = 200_000;
const STATUS_MAP = {
  A: "added",
  M: "modified",
  D: "deleted",
  T: "modified",
  U: "modified",
};
const BRACE_SUFFIXES = new Set([
  ".rs",
  ".go",
  ".java",
  ".php",
  ".js",
  ".jsx",
  ".ts",
  ".tsx",
]);
const LOOP_START_RE = /^(?:for|while)(?:\s|\()/;

export function validateCommitRange(value) {
  if (!value || value.startsWith("-") || !RANGE_RE.test(value)) {
    throw new DiffError("Invalid commit range");
  }
  return value;
}

function unescapeGit(value) {
  const bytes = [];
  let i = 0;
  while (i < value.length) {
    if (value[i] === "\\" && i + 1 < value.length) {
      const code = value[i + 1];
      const simple = { n: 10, t: 9, b: 8, "\\": 92, '"': 34 };
      if (code in simple) {
        bytes.push(simple[code]);
        i += 2;
        continue;
      }
      if (code >= "0" && code <= "7") {
        let end = i + 1;
        while (
          end < value.length &&
          end < i + 4 &&
          value[end] >= "0" &&
          value[end] <= "7"
        ) {
          end += 1;
        }
        bytes.push(Number.parseInt(value.slice(i + 1, end), 8));
        i = end;
        continue;
      }
    }
    bytes.push(...Buffer.from(value[i], "utf8"));
    i += 1;
  }
  return Buffer.from(bytes).toString("utf8");
}

function takeToken(value) {
  const trimmed = value.replace(/^ +/, "");
  if (!trimmed) return ["", ""];
  if (trimmed.startsWith('"')) {
    let i = 1;
    while (i < trimmed.length) {
      if (trimmed[i] === "\\") {
        i += 2;
        continue;
      }
      if (trimmed[i] === '"') {
        return [trimmed.slice(0, i + 1), trimmed.slice(i + 1)];
      }
      i += 1;
    }
    return [trimmed, ""];
  }
  const spaceIdx = trimmed.indexOf(" ");
  if (spaceIdx === -1) return [trimmed, ""];
  return [trimmed.slice(0, spaceIdx), trimmed.slice(spaceIdx + 1)];
}

function pathFromToken(token) {
  let inner = token;
  if (inner.startsWith('"') && inner.endsWith('"')) {
    inner = unescapeGit(inner.slice(1, -1));
  }
  if (inner.startsWith("a/") || inner.startsWith("b/")) {
    return inner.slice(2);
  }
  return inner;
}

export function splitDiffHeader(line) {
  const rest = line.slice("diff --git ".length);
  if (!rest.startsWith('"') && rest.startsWith("a/")) {
    if ((rest.length - 5) % 2 === 0) {
      const half = (rest.length - 5) / 2;
      const candidate = rest.slice(2, 2 + half);
      if (rest === `a/${candidate} b/${candidate}`) {
        return [candidate, candidate];
      }
    }
  }
  const [left, afterLeft] = takeToken(rest);
  const [right] = takeToken(afterLeft);
  if (!left || !right) return null;
  return [pathFromToken(left), pathFromToken(right)];
}

function renamePath(raw) {
  const rest = raw.slice("rename to ".length);
  if (rest.startsWith('"')) {
    const [token] = takeToken(rest);
    return token ? pathFromToken(token) : "";
  }
  return rest.split("\t")[0];
}

function destinationPath(raw) {
  const rest = raw.slice(4);
  let p = "";
  if (rest.startsWith('"')) {
    const [token] = takeToken(rest);
    p = token ? pathFromToken(token) : "";
  } else {
    p = rest.split("\t")[0];
    if (p.startsWith("b/")) p = p.slice(2);
  }
  if (!p || p === "/dev/null") return null;
  return p;
}

function retarget(currentPath, counts, updated) {
  if (!updated || updated === currentPath) return currentPath;
  if (
    currentPath &&
    counts.has(currentPath) &&
    counts.get(currentPath)[0] === 0 &&
    counts.get(currentPath)[1] === 0
  ) {
    counts.delete(currentPath);
  }
  if (!counts.has(updated)) {
    counts.set(updated, [0, 0]);
  }
  return updated;
}

function advanceBraces(text, braceDepth, loopDepths, pendingLoop) {
  const starts = LOOP_START_RE.test(text.trimStart());
  let arm = pendingLoop || starts;
  let pending = pendingLoop;
  if (starts && !text.includes("{")) {
    pending = true;
  }
  let depth = braceDepth;
  let loops = loopDepths;
  for (const ch of text) {
    if (ch === "{") {
      depth += 1;
      if (arm) {
        loops = [...loops, depth];
        arm = false;
        pending = false;
      }
    } else if (ch === "}") {
      loops = loops.filter((d) => d < depth);
      depth = Math.max(0, depth - 1);
    }
  }
  return [depth, loops, pending];
}

function extLower(filePath) {
  return path.posix.extname(filePath || "").toLowerCase();
}

export function parseUnified(patch) {
  const added = [];
  const removed = [];
  const counts = new Map();
  let currentPath = null;
  let newLine = 0;
  let oldLine = 0;
  let inHunk = false;
  let loops = [];
  let braceDepth = 0;
  let loopDepths = [];
  let pendingLoop = false;
  let braceScoped = false;

  for (const raw of (patch || "").split(/\r?\n/)) {
    if (raw.startsWith("diff --git ")) {
      const parsed = splitDiffHeader(raw);
      currentPath = parsed ? parsed[1] : null;
      inHunk = false;
      loops = [];
      braceDepth = 0;
      loopDepths = [];
      pendingLoop = false;
      braceScoped = currentPath ? BRACE_SUFFIXES.has(extLower(currentPath)) : false;
      if (currentPath && !counts.has(currentPath)) {
        counts.set(currentPath, [0, 0]);
      }
      continue;
    }
    if (currentPath === null) continue;
    const hunk = raw.match(HUNK_RE);
    if (hunk) {
      oldLine = Number.parseInt(hunk[1], 10);
      newLine = Number.parseInt(hunk[2], 10);
      inHunk = true;
      loops = [];
      braceDepth = 0;
      loopDepths = [];
      pendingLoop = false;
      continue;
    }
    if (raw.startsWith("rename to ") && !inHunk) {
      currentPath = retarget(currentPath, counts, renamePath(raw));
      braceScoped = currentPath ? BRACE_SUFFIXES.has(extLower(currentPath)) : false;
      continue;
    }
    if (raw.startsWith("+++ ") && !inHunk) {
      currentPath = retarget(currentPath, counts, destinationPath(raw));
      braceScoped = currentPath ? BRACE_SUFFIXES.has(extLower(currentPath)) : false;
      continue;
    }
    if (!inHunk || raw.startsWith("\\")) continue;
    const prefix = raw.slice(0, 1);
    const text = raw.slice(1);
    if (prefix !== "+" && prefix !== "-" && prefix !== " ") continue;
    const indent = text.length - text.replace(/^ +/, "").length;
    if (text.trim()) {
      while (loops.length && indent <= loops[loops.length - 1]) {
        loops.pop();
      }
    }
    if (prefix === "+") {
      counts.get(currentPath)[0] += 1;
      const inLoop =
        loops.length > 0 ||
        (braceScoped && loopDepths.some((depth) => braceDepth >= depth));
      added.push({ path: currentPath, line: newLine, text, inLoop });
      newLine += 1;
    } else if (prefix === "-") {
      counts.get(currentPath)[1] += 1;
      removed.push([currentPath, oldLine]);
      oldLine += 1;
    } else {
      newLine += 1;
      oldLine += 1;
    }
    const stripped = text.trimStart();
    if (
      stripped.startsWith("for ") ||
      stripped.startsWith("while ") ||
      stripped.startsWith("for(") ||
      stripped.startsWith("while(")
    ) {
      loops.push(indent);
    }
    if (braceScoped) {
      [braceDepth, loopDepths, pendingLoop] = advanceBraces(
        text,
        braceDepth,
        loopDepths,
        pendingLoop
      );
    }
  }
  return { added, counts, removed };
}

export function addedLines(patch) {
  return parseUnified(patch).added;
}

export function removedLines(patch) {
  return parseUnified(patch).removed;
}

function statusesFromPatch(patch) {
  const statuses = new Map();
  let currentPath = null;
  for (const raw of (patch || "").split(/\r?\n/)) {
    if (raw.startsWith("diff --git ")) {
      const parsed = splitDiffHeader(raw);
      currentPath = parsed ? parsed[1] : null;
      if (currentPath && !statuses.has(currentPath)) {
        statuses.set(currentPath, "modified");
      }
      continue;
    }
    if (currentPath === null) continue;
    if (raw.startsWith("new file mode") || raw.startsWith("--- /dev/null")) {
      statuses.set(currentPath, "added");
    } else if (
      raw.startsWith("deleted file mode") ||
      raw.startsWith("+++ /dev/null")
    ) {
      statuses.set(currentPath, "deleted");
    } else if (raw.startsWith("rename to ")) {
      currentPath = renamePath(raw);
      statuses.set(currentPath, "renamed");
    } else if (raw.startsWith("+++ ")) {
      const dest = destinationPath(raw);
      if (dest && dest !== currentPath) {
        if (!statuses.has(dest)) {
          statuses.set(dest, statuses.get(currentPath) || "modified");
        }
        currentPath = dest;
      }
    }
  }
  return statuses;
}

export function withoutPaths(patch, pathsSet) {
  if (!pathsSet.size || !patch) return patch;
  const parts = patch.split(/(?=^diff --git )/m);
  const kept = [];
  for (const part of parts) {
    if (part.startsWith("diff --git ")) {
      const firstLine = part.split(/\r?\n/, 1)[0];
      const header = splitDiffHeader(firstLine);
      if (header && pathsSet.has(header[1])) continue;
    }
    kept.push(part);
  }
  return kept.join("");
}

export function patchFromFiles(files) {
  const parts = [];
  for (const [filePath, text] of files) {
    const lines = text.length ? text.split(/\r?\n/) : [""];
    const body = lines.map((line) => `+${line}`).join("\n");
    parts.push(
      `diff --git a/${filePath} b/${filePath}\n--- /dev/null\n+++ b/${filePath}\n@@ -0,0 +1,${lines.length} @@\n${body}\n`
    );
  }
  return parts.join("");
}

export function changeFromPatch(patchInput, source) {
  let patch = patchInput || "";
  let truncated = false;
  if (patch.length > MAX_PATCH) {
    patch = patch.slice(0, MAX_PATCH);
    truncated = true;
  }
  const { counts } = parseUnified(patch);
  const inferred = statusesFromPatch(patch);
  const files = [];
  let additions = 0;
  let deletions = 0;
  for (const [filePath, [add, del]] of counts.entries()) {
    files.push({
      path: filePath,
      status: inferred.get(filePath) || "modified",
      additions: add,
      deletions: del,
      previous_path: null,
    });
    additions += add;
    deletions += del;
  }
  return {
    source,
    files,
    additions,
    deletions,
    patch,
    documents: {},
    truncated,
  };
}

function runGit(repo, args) {
  try {
    return execFileSync("git", args, {
      cwd: repo,
      encoding: "utf8",
      timeout: 15000,
      maxBuffer: 10 * 1024 * 1024,
      stdio: ["ignore", "pipe", "pipe"],
    });
  } catch (err) {
    const detail = (
      err.stderr?.toString() ||
      err.stdout?.toString() ||
      err.message ||
      "git command failed"
    ).trim();
    throw new DiffError(detail);
  }
}

function gitRoot(repo) {
  const toplevel = path.resolve(
    runGit(repo, ["rev-parse", "--show-toplevel"]).trim()
  );
  if (path.resolve(repo) === toplevel) return [toplevel, null];
  return [toplevel, path.relative(toplevel, repo).split(path.sep).join("/")];
}

function parseRawZ(blob) {
  const parts = blob.split("\0").filter(Boolean);
  const files = [];
  let i = 0;
  while (i < parts.length) {
    const meta = parts[i];
    if (!meta.startsWith(":")) {
      i += 1;
      continue;
    }
    const status = meta.split(" ").pop();
    i += 1;
    if (i >= parts.length) break;
    const first = parts[i];
    i += 1;
    let previous = null;
    let filePath = first;
    if (status[0] === "R" || status[0] === "C") {
      if (i >= parts.length) break;
      previous = first;
      filePath = parts[i];
      i += 1;
    }
    const kind =
      status[0] === "R"
        ? "renamed"
        : status[0] === "C"
          ? "copied"
          : STATUS_MAP[status[0]] || "modified";
    files.push({
      path: filePath,
      status: kind,
      additions: 0,
      deletions: 0,
      previous_path: previous,
    });
  }
  return files;
}

function gitToken(prefix, filePath) {
  const token = `${prefix}/${filePath}`;
  if (/[ "\\\t]/.test(token)) {
    const escaped = token.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
    return `"${escaped}"`;
  }
  return token;
}

function syntheticPatch(filePath, text) {
  const body = text.split(/\r?\n/);
  const header = `diff --git ${gitToken("a", filePath)} ${gitToken("b", filePath)}`;
  const hunk = `@@ -0,0 +1,${Math.max(body.length, 1)} @@`;
  const lines = [
    header,
    "new file mode 100644",
    "--- /dev/null",
    `+++ ${gitToken("b", filePath)}`,
    hunk,
    ...body.map((l) => `+${l}`),
  ];
  return lines.join("\n") + "\n";
}

function collectUntracked(toplevel, pathspec, seen) {
  const listed = runGit(toplevel, [
    "ls-files",
    "--others",
    "--exclude-standard",
    "-z",
    "--",
    pathspec || ".",
  ]);
  const files = [];
  const sections = [];
  for (const name of listed.split("\0")) {
    if (!name || seen.has(name)) continue;
    const absolute = path.join(toplevel, name);
    try {
      if (!fs.statSync(absolute).isFile()) continue;
      const buf = fs.readFileSync(absolute).subarray(0, MAX_UNTRACKED_BYTES);
      if (buf.subarray(0, 1024).includes(0)) {
        files.push({
          path: name,
          status: "added",
          additions: 0,
          deletions: 0,
          previous_path: null,
        });
        continue;
      }
      const text = buf.toString("utf8");
      files.push({
        path: name,
        status: "added",
        additions: text.split(/\r?\n/).length,
        deletions: 0,
        previous_path: null,
      });
      sections.push(syntheticPatch(name, text));
    } catch {
      continue;
    }
  }
  return [files, sections.join("")];
}

export class DiffParser {
  parse(repositoryPath, source = "working", commitRange = null) {
    if (!["working", "staged", "committed"].includes(source)) {
      throw new DiffError("Unknown diff source");
    }
    const repo = path.resolve(repositoryPath || ".");
    const [toplevel, pathspec] = gitRoot(repo);
    let label = source;
    const base = ["diff", "--no-ext-diff", "--no-color"];
    if (source === "staged") {
      base.push("--cached");
    } else if (source === "committed") {
      const rev = validateCommitRange(commitRange || "HEAD~1..HEAD");
      base.push(rev);
      label = rev;
    }
    const spec = pathspec ? ["--", pathspec] : [];
    const rawOut = runGit(toplevel, [...base, "--raw", "-z", ...spec]);
    let patch = runGit(toplevel, [...base, "--unified=3", ...spec]);
    const rawFiles = parseRawZ(rawOut);
    const { counts } = parseUnified(patch);
    const inferred = statusesFromPatch(patch);
    const files = [];
    const seen = new Set();
    for (const item of rawFiles) {
      seen.add(item.path);
      const pair = counts.get(item.path);
      if (!pair) {
        files.push(item);
      } else {
        files.push({ ...item, additions: pair[0], deletions: pair[1] });
      }
    }
    for (const [filePath, [add, del]] of counts.entries()) {
      if (seen.has(filePath)) continue;
      files.push({
        path: filePath,
        status: inferred.get(filePath) || "modified",
        additions: add,
        deletions: del,
        previous_path: null,
      });
    }
    let truncated = false;
    if (source === "working") {
      const [extra, extraPatch] = collectUntracked(
        toplevel,
        pathspec,
        new Set(files.map((f) => f.path))
      );
      files.push(...extra);
      if (extraPatch) patch = `${patch}${extraPatch}`;
    }
    if (patch.length > MAX_PATCH) {
      patch = patch.slice(0, MAX_PATCH);
      truncated = true;
    }
    return {
      source: label,
      files,
      additions: files.reduce((sum, f) => sum + f.additions, 0),
      deletions: files.reduce((sum, f) => sum + f.deletions, 0),
      patch,
      documents: {},
      truncated,
    };
  }
}
