import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

export class ConfigError extends Error {
  constructor(message) {
    super(message);
    this.name = "ConfigError";
  }
}

export const DEFAULT_IGNORES = [
  "dist/**",
  "build/**",
  "vendor/**",
  "node_modules/**",
  "package-lock.json",
  "pnpm-lock.yaml",
  "yarn.lock",
  "poetry.lock",
  "*.min.js",
  "*.min.css",
];

const PROFILES = new Set(["chill", "balanced", "assertive"]);

let envLoaded = false;

export function loadEnv() {
  if (envLoaded) return;
  envLoaded = true;
  const envPath = path.resolve(process.cwd(), ".env");
  if (!fs.existsSync(envPath)) return;
  try {
    const content = fs.readFileSync(envPath, "utf8");
    for (const rawLine of content.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line || line.startsWith("#")) continue;
      const eq = line.indexOf("=");
      if (eq === -1) continue;
      const key = line.slice(0, eq).trim();
      let value = line.slice(eq + 1).trim();
      if (
        (value.startsWith('"') && value.endsWith('"')) ||
        (value.startsWith("'") && value.endsWith("'"))
      ) {
        value = value.slice(1, -1);
      }
      if (!(key in process.env)) {
        process.env[key] = value;
      }
    }
  } catch {
    // Ignore unreadable .env
  }
}

function resolveDir(value) {
  const expanded = value.startsWith("~/")
    ? path.join(process.env.HOME || "", value.slice(2))
    : value;
  return path.resolve(process.cwd(), expanded);
}

export function getSettings() {
  loadEnv();
  const repository = resolveDir(process.env.TRISHUL_REPOSITORY || ".");
  const allowedRaw = (process.env.TRISHUL_ALLOWED_ROOT || "").trim();
  const allowedRoot = allowedRaw ? resolveDir(allowedRaw) : repository;
  const parsedLimit = Number.parseInt(
    process.env.TRISHUL_MAX_CONTEXT_FILES || "12",
    10
  );
  const maxContextFiles = Number.isFinite(parsedLimit)
    ? Math.max(1, parsedLimit)
    : 12;
  const corsRaw =
    process.env.TRISHUL_CORS_ORIGINS ||
    "http://127.0.0.1:3000,http://localhost:3000";
  const corsOrigins = corsRaw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

  return {
    repository,
    allowedRoot,
    maxContextFiles,
    llmProvider:
      (process.env.TRISHUL_LLM_PROVIDER || "mock").trim().toLowerCase() ||
      "mock",
    corsOrigins: corsOrigins.length ? corsOrigins : ["http://localhost:3000"],
    apiToken: (process.env.TRISHUL_API_TOKEN || "").trim() || null,
    openaiApiKey: (process.env.OPENAI_API_KEY || "").trim() || null,
    openaiBaseUrl: (
      process.env.OPENAI_BASE_URL || "https://api.openai.com/v1"
    )
      .trim()
      .replace(/\/+$/, ""),
    openaiModel:
      (process.env.OPENAI_MODEL || "gpt-4o-mini").trim() || "gpt-4o-mini",
    githubRepo: (process.env.TRISHUL_GITHUB_REPO || "").trim() || null,
  };
}

export function getWorkspaceMode() {
  loadEnv();
  const explicit = (process.env.TRISHUL_WORKSPACE || "").trim().toLowerCase();
  if (explicit === "local" || explicit === "hosted") {
    return { mode: explicit, local_reviews: explicit === "local" };
  }
  const hasGit = fs.existsSync(
    path.join(getSettings().repository, ".git")
  );
  const mode = process.env.VERCEL || !hasGit ? "hosted" : "local";
  return { mode, local_reviews: mode === "local" };
}

const GITHUB_PULL_RE =
  /github\.com[:/](?<owner>[^/\s]+)\/(?<repo>[^/\s#]+)\/pull\/(?<number>\d+)/i;
const GITHUB_REPO_RE =
  /github\.com[:/](?<owner>[^/\s]+)\/(?<repo>[^/\s#?]+?)(?:\.git)?\/?$/i;
const PULL_NUMBER_RE = /(?:\/pull\/|#)(\d+)\s*$/;

function extractPullNumber(value) {
  if (/^\d+$/.test(value)) return value;
  const match = value.match(PULL_NUMBER_RE);
  return match ? match[1] : null;
}

export function routeReviewSource(repositoryPath, pullRequest) {
  let reqPath = (repositoryPath || "").trim();
  let pull = (pullRequest || "").trim();
  const pastedPull = reqPath.match(GITHUB_PULL_RE);
  if (pastedPull && !pull) {
    pull = `${pastedPull.groups.owner}/${pastedPull.groups.repo}#${pastedPull.groups.number}`;
    reqPath = "";
  } else if (pastedPull) {
    reqPath = `https://github.com/${pastedPull.groups.owner}/${pastedPull.groups.repo}`;
  }
  const repo = reqPath ? reqPath.match(GITHUB_REPO_RE) : null;
  if (repo) {
    const slug = `${repo.groups.owner}/${repo.groups.repo}`;
    const number = extractPullNumber(pull);
    if (number) {
      return {
        repositoryPath: null,
        pullRequest: `${slug}#${number}`,
        codebase: null,
      };
    }
    return { repositoryPath: null, pullRequest: null, codebase: slug };
  }
  return {
    repositoryPath: reqPath || null,
    pullRequest: pull || null,
    codebase: null,
  };
}

export function isWithinRoot(target, root) {
  const rel = path.relative(root, target);
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

export function resolveRepository(requested, settings) {
  const target =
    requested && requested.trim()
      ? resolveDir(requested.trim())
      : settings.repository;
  const root = settings.allowedRoot;
  if (!isWithinRoot(target, root)) {
    throw new ConfigError("Repository path is outside the allowed root");
  }
  if (!fs.existsSync(target) || !fs.statSync(target).isDirectory()) {
    throw new ConfigError("Repository path is not a directory");
  }
  return target;
}

function unquoteYaml(val) {
  const trimmed = val.trim();
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

function parseSimpleYaml(text) {
  const result = {};
  let currentListKey = null;
  for (const rawLine of text.split(/\r?\n/)) {
    const commentStripped = rawLine.replace(/(^|\s)#.*$/, "");
    if (!commentStripped.trim()) continue;
    const indent = commentStripped.length - commentStripped.trimStart().length;
    const trimmed = commentStripped.trim();
    if (trimmed.startsWith("- ") && currentListKey && indent > 0) {
      const item = unquoteYaml(trimmed.slice(2));
      if (item) result[currentListKey].push(item);
      continue;
    }
    const colon = trimmed.indexOf(":");
    if (colon === -1) {
      throw new ConfigError("Could not read .trishul.yml: invalid mapping");
    }
    const key = trimmed.slice(0, colon).trim();
    const rest = trimmed.slice(colon + 1).trim();
    if (!rest) {
      result[key] = [];
      currentListKey = key;
    } else if (rest.startsWith("[") && rest.endsWith("]")) {
      const inner = rest.slice(1, -1).trim();
      result[key] = inner
        ? inner.split(",").map((s) => unquoteYaml(s)).filter(Boolean)
        : [];
      currentListKey = null;
    } else {
      result[key] = unquoteYaml(rest);
      currentListKey = null;
    }
  }
  return result;
}

function parseReviewConfigText(text) {
  const loaded = parseSimpleYaml(text);
  const toList = (key) => {
    const val = loaded[key];
    if (val === undefined || val === null) return [];
    if (typeof val === "string") return val ? [val] : [];
    if (Array.isArray(val) && val.every((item) => typeof item === "string")) {
      return val.filter(Boolean);
    }
    throw new ConfigError(`.trishul.yml ${key} must be a list of strings`);
  };
  let largeChange = null;
  if (loaded.large_change !== undefined && loaded.large_change !== "") {
    const num = Number(loaded.large_change);
    if (!Number.isInteger(num) || num < 1) {
      throw new ConfigError(".trishul.yml large_change must be a positive integer");
    }
    largeChange = num;
  }
  return {
    profile: typeof loaded.profile === "string" ? loaded.profile.trim() : null,
    ignore: toList("ignore"),
    block_merge_on: toList("block_merge_on"),
    critical_paths: toList("critical_paths"),
    large_change: largeChange,
  };
}

function configRoots(repository) {
  const roots = [];
  try {
    const stdout = execFileSync("git", ["rev-parse", "--show-toplevel"], {
      cwd: repository,
      encoding: "utf8",
      timeout: 5000,
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
    if (stdout) roots.push(path.resolve(stdout));
  } catch {
    // Not a git repository
  }
  const resolved = path.resolve(repository);
  if (!roots.includes(resolved)) roots.push(resolved);
  return roots;
}

function uniqueStrings(items) {
  return [...new Set(items)];
}

export function loadReviewConfig(repository) {
  let config = {
    profile: "balanced",
    ignore: [...DEFAULT_IGNORES],
    block_merge_on: [],
    critical_paths: [],
    large_change: 300,
  };
  for (const root of configRoots(repository)) {
    const filePath = path.join(root, ".trishul.yml");
    if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
      const parsed = parseReviewConfigText(fs.readFileSync(filePath, "utf8"));
      config = {
        profile:
          parsed.profile && PROFILES.has(parsed.profile)
            ? parsed.profile
            : config.profile,
        ignore: uniqueStrings([...config.ignore, ...parsed.ignore]),
        block_merge_on: uniqueStrings([
          ...config.block_merge_on,
          ...parsed.block_merge_on,
        ]),
        critical_paths: uniqueStrings([
          ...config.critical_paths,
          ...parsed.critical_paths,
        ]),
        large_change: parsed.large_change || config.large_change,
      };
    }
  }
  return config;
}

function globToRegExp(pattern) {
  const escaped = pattern
    .replace(/[.+^${}()|[\]\\]/g, "\\$&")
    .replace(/\*\*/g, "__DOUBLE_STAR__")
    .replace(/\*/g, "[^/]*")
    .replace(/\?/g, "[^/]")
    .replace(/__DOUBLE_STAR__/g, ".*");
  return new RegExp(`^${escaped}$`);
}

export function matchesIgnore(filePath, patterns) {
  const baseName = path.posix.basename(filePath);
  for (const pattern of patterns) {
    if (pattern.endsWith("/**")) {
      const prefix = pattern.slice(0, -3).replace(/\/+$/, "");
      if (filePath === prefix || filePath.startsWith(prefix + "/")) {
        return true;
      }
    } else {
      const re = globToRegExp(pattern);
      if (re.test(filePath) || re.test(baseName)) {
        return true;
      }
    }
  }
  return false;
}
