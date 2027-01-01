import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { changeFromPatch, patchFromFiles } from "./diff.js";
import { DOC_SUFFIXES } from "./agents.js";
import { isCIPath } from "./review.js";

export class GitHubError extends Error {
  constructor(message) {
    super(message);
    this.name = "GitHubError";
  }
}

const PR_URL_RE =
  /github\.com[:/](?<owner>[^/]+)\/(?<repo>[^/#]+)\/pull\/(?<number>\d+)/;
const PR_SHORT_RE = /^(?<owner>[^/\s]+)\/(?<repo>[^#\s]+)#(?<number>\d+)$/;
const REPO_RE = /^[^/\s]+\/[^/\s]+$/;
const SOURCE_SUFFIXES = new Set([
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
  ".md",
  ".mdx",
  ".rst",
]);
const SKIPPED_TREE = [
  "node_modules/",
  "vendor/",
  "dist/",
  "build/",
  ".git/",
  "coverage/",
  "__pycache__/",
];
const CI_HINTS = [
  "test",
  "ci",
  "lint",
  "docs",
  "dco",
  "link",
  "coverage",
  "pre-commit",
  "pre-merge",
  "pull",
];

function isReviewable(filePath) {
  const lowered = `${filePath.toLowerCase()}/`;
  if (SKIPPED_TREE.some((part) => lowered.includes(part))) return false;
  return SOURCE_SUFFIXES.has(path.posix.extname(filePath).toLowerCase());
}

function treeRank(a, b) {
  const rank = (p) => {
    const name = path.posix.basename(p);
    const isTest =
      name.startsWith("test_") ||
      name.startsWith("spec.") ||
      [".test.js", ".test.ts", ".spec.ts", ".spec.js", "_test.py"].some((e) =>
        name.endsWith(e)
      ) ||
      `/${p}`.includes("/test");
    return isTest ? 1 : 0;
  };
  return rank(a) - rank(b) || a.localeCompare(b);
}

function ciRank(a, b) {
  const rank = (p) =>
    CI_HINTS.some((hint) => p.toLowerCase().includes(hint)) ? 0 : 1;
  return rank(a) - rank(b) || a.toLowerCase().localeCompare(b.toLowerCase());
}

export function parsePullRequest(value, fallbackRepo = null) {
  const text = (value || "").trim().replace(/\.git$/, "");
  const match = text.match(PR_URL_RE) || text.match(PR_SHORT_RE);
  if (match) {
    return {
      repo: `${match.groups.owner}/${match.groups.repo}`,
      number: Number.parseInt(match.groups.number, 10),
    };
  }
  if (/^\d+$/.test(text)) {
    if (!fallbackRepo || !REPO_RE.test(fallbackRepo)) {
      throw new GitHubError(
        "Set TRISHUL_GITHUB_REPO or a GitHub remote to review a pull request number"
      );
    }
    return { repo: fallbackRepo, number: Number.parseInt(text, 10) };
  }
  throw new GitHubError(
    "Pull request must be a GitHub URL, owner/repo#123, or a pull request number"
  );
}

function githubHeaders(accept = "application/vnd.github+json") {
  const token = (
    process.env.GITHUB_TOKEN ||
    process.env.GH_TOKEN ||
    ""
  ).trim();
  const headers = {
    Accept: accept,
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "trishul-review-workspace",
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

async function ghFetch(endpoint, accept = "application/vnd.github+json") {
  const url = `https://api.github.com/${endpoint.replace(/^\/+/, "")}`;
  let response;
  try {
    response = await fetch(url, { headers: githubHeaders(accept) });
  } catch (err) {
    throw new GitHubError(`GitHub API request failed: ${err.message}`);
  }
  const text = await response.text();
  if (!response.ok) {
    let detail = text || "GitHub API request failed";
    try {
      const parsed = JSON.parse(text);
      if (parsed.message) detail = parsed.message;
    } catch {
      // keep raw text
    }
    throw new GitHubError(String(detail));
  }
  return text;
}

async function ghJson(endpoint) {
  const text = await ghFetch(endpoint);
  try {
    return JSON.parse(text);
  } catch {
    throw new GitHubError("GitHub returned invalid JSON");
  }
}

export class GitHubClient {
  async load(pullRequest, settings) {
    const { repo, number } = parsePullRequest(pullRequest, settings.githubRepo);
    const pr = await ghJson(`repos/${repo}/pulls/${number}`);
    const patch = await ghFetch(
      `repos/${repo}/pulls/${number}`,
      "application/vnd.github.v3.diff"
    );
    const commit = String(pr.head?.sha || "");
    const headRef = String(pr.head?.ref || "pull-request");
    const change = changeFromPatch(patch, `${repo}#${number}`);
    const files = change.files.map((item) => item.path).sort();
    const summary = {
      name: repo.split("/", 2)[1],
      branch: headRef,
      commit: commit ? commit.slice(0, 7) : null,
      languages: [],
      frameworks: [],
      files,
      test_files: [],
      config_files: [],
      file_count: files.length,
      files_truncated: false,
    };
    return {
      repository: repo,
      number: Number(pr.number || number),
      url: String(pr.html_url || `https://github.com/${repo}/pull/${number}`),
      commit,
      headRef,
      change,
      summary,
    };
  }

  async readBlob(slug, filePath, ref) {
    const safePath = filePath
      .split("/")
      .map((seg) => encodeURIComponent(seg))
      .join("/");
    const safeRef = encodeURIComponent(ref);
    try {
      const payload = await ghJson(
        `repos/${slug}/contents/${safePath}?ref=${safeRef}`
      );
      if (
        !payload ||
        payload.encoding !== "base64" ||
        typeof payload.content !== "string"
      ) {
        return null;
      }
      const text = Buffer.from(payload.content, "base64").toString("utf8");
      if (text.includes("\0") || text.length > 60_000) return null;
      return text;
    } catch {
      return null;
    }
  }

  async loadCodebase(slug) {
    const meta = await ghJson(`repos/${slug}`);
    if (!meta || typeof meta.default_branch !== "string") {
      throw new GitHubError(`GitHub did not return a repository for ${slug}`);
    }
    const branch = meta.default_branch;
    const head = await ghJson(
      `repos/${slug}/commits/${encodeURIComponent(branch)}`
    );
    const commit = head?.sha;
    if (typeof commit !== "string" || !commit) {
      throw new GitHubError(
        `GitHub did not return the latest commit for ${slug}`
      );
    }
    const tree = await ghJson(
      `repos/${slug}/git/trees/${encodeURIComponent(commit)}?recursive=1`
    );
    if (!tree || !Array.isArray(tree.tree)) {
      throw new GitHubError(`GitHub did not return the file tree for ${slug}`);
    }
    const paths = tree.tree
      .filter(
        (item) =>
          item &&
          item.type === "blob" &&
          typeof item.path === "string" &&
          isReviewable(item.path)
      )
      .map((item) => item.path)
      .sort(treeRank);
    const chosen = [];
    const documents = {};
    for (const filePath of paths) {
      if (chosen.length >= 24) break;
      const text = await this.readBlob(slug, filePath, branch);
      if (text === null) continue;
      chosen.push([filePath, text]);
      if (DOC_SUFFIXES.has(path.posix.extname(filePath).toLowerCase())) {
        documents[filePath] = text;
      }
    }
    if (!chosen.length) {
      throw new GitHubError(`No reviewable source files were found in ${slug}`);
    }
    const change = changeFromPatch(patchFromFiles(chosen), `${slug}@${branch}`);
    if (paths.length > chosen.length || tree.truncated) {
      change.truncated = true;
    }
    if (Object.keys(documents).length) {
      change.documents = documents;
    }
    const summary = {
      name: slug.split("/", 2)[1],
      branch,
      commit: commit.slice(0, 7),
      languages: [],
      frameworks: [],
      files: chosen.map(([p]) => p),
      test_files: [],
      config_files: [],
      file_count: chosen.length,
      files_truncated: paths.length > chosen.length || Boolean(tree.truncated),
    };
    return { change, summary, commit };
  }

  async fetchText(snapshot, filePath) {
    const safePath = filePath
      .split("/")
      .map((seg) => encodeURIComponent(seg))
      .join("/");
    const payload = await ghJson(
      `repos/${snapshot.repository}/contents/${safePath}?ref=${encodeURIComponent(snapshot.commit)}`
    );
    if (
      !payload ||
      payload.encoding !== "base64" ||
      typeof payload.content !== "string"
    ) {
      throw new GitHubError(`Could not read ${filePath} from the pull request`);
    }
    const text = Buffer.from(payload.content, "base64").toString("utf8");
    if (text.length > 200_000) {
      throw new GitHubError(`${filePath} is too large to review as documentation`);
    }
    return text;
  }

  async ciSources(snapshot) {
    const payload = await ghJson(
      `repos/${snapshot.repository}/git/trees/${encodeURIComponent(snapshot.commit)}?recursive=1`
    );
    if (!payload || !Array.isArray(payload.tree)) {
      throw new GitHubError("GitHub did not return a repository tree");
    }
    if (payload.truncated) {
      throw new GitHubError(
        "The repository tree was truncated before CI files could be listed"
      );
    }
    const paths = payload.tree
      .filter(
        (item) =>
          item &&
          item.type === "blob" &&
          typeof item.path === "string" &&
          isCIPath(item.path)
      )
      .map((item) => item.path)
      .sort(ciRank);
    const out = {};
    for (const filePath of paths.slice(0, 12)) {
      try {
        out[filePath] = await this.fetchText(snapshot, filePath);
      } catch {
        continue;
      }
    }
    return out;
  }

  async commitChecks(snapshot) {
    const runs = [];
    for (let page = 1; page <= 2; page += 1) {
      const payload = await ghJson(
        `repos/${snapshot.repository}/commits/${encodeURIComponent(snapshot.commit)}/check-runs?per_page=100&page=${page}`
      );
      const batch = payload?.check_runs;
      if (!Array.isArray(batch)) {
        throw new GitHubError("GitHub did not return check runs");
      }
      runs.push(...batch.filter((item) => item && typeof item === "object"));
      if (batch.length < 100) break;
    }
    return runs;
  }

  async materializeFile(slug, relative) {
    if (
      !relative ||
      relative.startsWith("/") ||
      relative.split("/").includes("..")
    ) {
      throw new GitHubError("Finding file is outside the repository");
    }
    const meta = await ghJson(`repos/${slug}`);
    const branch = meta?.default_branch;
    if (typeof branch !== "string" || !branch) {
      throw new GitHubError(`GitHub did not return a repository for ${slug}`);
    }
    const text = await this.readBlob(slug, relative, branch);
    if (text === null) {
      throw new GitHubError(`Could not read ${relative} from ${slug}`);
    }
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "trishul-remote-"));
    const target = path.resolve(root, relative);
    const rel = path.relative(root, target);
    if (rel.startsWith("..") || path.isAbsolute(rel)) {
      throw new GitHubError("Finding file is outside the repository");
    }
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, text, "utf8");
    return root;
  }
}
