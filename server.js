import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import express from "express";
import {
  ConfigError,
  getSettings,
  getWorkspaceMode,
  loadEnv,
  resolveRepository,
  routeReviewSource,
} from "./server/config.js";
import { ReviewOrchestrator } from "./server/orchestrator.js";
import { GitHubClient, GitHubError } from "./server/github.js";
import { FixWorkflow, prepareFix } from "./server/fixes.js";

loadEnv();

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.join(__dirname, "apps", "web");
const WEB_DIST = path.join(WEB_ROOT, "dist");
const WEB_DIST_INDEX = path.join(WEB_DIST, "index.html");
const PORT = Number.parseInt(process.env.PORT || "3000", 10) || 3000;
const HOST = "0.0.0.0";

const app = express();
app.use(express.json({ limit: "2mb" }));

app.use((req, res, next) => {
  const settings = getSettings();
  const origin = req.headers.origin;
  if (origin && settings.corsOrigins.includes(origin)) {
    res.setHeader("Access-Control-Allow-Origin", origin);
    res.setHeader("Access-Control-Allow-Methods", "GET,POST");
    res.setHeader("Access-Control-Allow-Headers", "Authorization,Content-Type");
  }
  if (req.method === "OPTIONS") {
    return res.status(204).end();
  }
  return next();
});

const orchestrator = new ReviewOrchestrator();
const github = new GitHubClient();
const fixWorkflow = new FixWorkflow();

function requireToken(req, res, next) {
  const token = getSettings().apiToken;
  if (!token) return next();
  if (req.headers.authorization !== `Bearer ${token}`) {
    return res.status(401).json({ detail: "Unauthorized" });
  }
  return next();
}

async function repositoryForFix(repositoryPath, relativeFile) {
  const routed = routeReviewSource(repositoryPath, null);
  if (routed.codebase) {
    try {
      return await github.materializeFile(routed.codebase, relativeFile);
    } catch (err) {
      if (err instanceof GitHubError) {
        throw new ConfigError(err.message);
      }
      throw err;
    }
  }
  return resolveRepository(repositoryPath, getSettings());
}

app.get("/api/health", (_req, res) => {
  res.json({ status: "ok" });
});

app.get("/api/workspace", (_req, res) => {
  res.json(getWorkspaceMode());
});

app.post("/api/reviews", requireToken, async (req, res) => {
  try {
    const result = await orchestrator.review(req.body || {});
    res.json(result);
  } catch (err) {
    if (err instanceof ConfigError) {
      return res.status(400).json({ detail: err.message });
    }
    console.error("Review failed:", err);
    return res.status(500).json({ detail: err.message || "Internal server error" });
  }
});

app.get("/api/evidence/status", requireToken, (_req, res) => {
  loadEnv();
  const zetarisConfigured = Boolean(
    (process.env.ZETARIS_REST_URL || "").trim() &&
      ((process.env.ZETARIS_API_KEY || "").trim() ||
        ((process.env.ZETARIS_USERNAME || "").trim() &&
          (process.env.ZETARIS_PASSWORD || "").trim()))
  );
  res.json({
    zetaris: zetarisConfigured,
    history: Boolean((process.env.TRISHUL_HISTORY_DSN || "").trim()),
  });
});

app.post("/api/evidence", requireToken, (_req, res) => {
  res.status(400).json({
    detail:
      "Set ZETARIS_REST_URL, and ZETARIS_API_KEY or ZETARIS_USERNAME and ZETARIS_PASSWORD, to query Zetaris",
  });
});

app.get("/api/meterless/status", requireToken, (req, res) => {
  loadEnv();
  const active =
    (process.env.TRISHUL_LLM_PROVIDER || "mock").trim().toLowerCase() ===
    "meterless";
  const mode =
    req.query.mode === "nemotron"
      ? "nemotron"
      : (process.env.METERLESS_MODE || "auto").trim().toLowerCase() ===
          "nemotron"
        ? "nemotron"
        : "auto";
  res.json({
    state: "offline",
    active,
    base_url:
      (process.env.METERLESS_BASE_URL || "http://127.0.0.1:8088/v1").trim(),
    mode,
    process_up: false,
    models: [],
    model: null,
    token_source: "none",
    detail: active
      ? "Meterless local runtime is unreachable from the hosted environment."
      : "Using Trishul deterministic review engine.",
  });
});

app.post("/api/meterless/token", requireToken, (_req, res) => {
  res.status(400).json({
    detail:
      "Meterless local runtime is not available in the hosted environment.",
  });
});

app.post("/api/fixes/preview", requireToken, async (req, res) => {
  try {
    const body = req.body || {};
    const repo = await repositoryForFix(body.repository_path, body.finding?.file);
    res.json(prepareFix(repo, body.finding));
  } catch (err) {
    if (err instanceof ConfigError) {
      return res.status(400).json({ detail: err.message });
    }
    return res.status(500).json({ detail: err.message || "Preview failed" });
  }
});

app.post("/api/fix-sessions", requireToken, async (req, res) => {
  try {
    const body = req.body || {};
    const repo = await repositoryForFix(body.repository_path, body.finding?.file);
    const session = fixWorkflow.create(
      repo,
      body.finding,
      body.review_id || "local-review"
    );
    res.json(session);
  } catch (err) {
    return res.status(400).json({ detail: err.message || "Could not create fix session" });
  }
});

app.get("/api/fix-sessions/:sessionId", requireToken, (req, res) => {
  try {
    res.json(fixWorkflow.get(req.params.sessionId));
  } catch (err) {
    res.status(404).json({ detail: err.message });
  }
});

app.post("/api/fix-sessions/:sessionId/approve", requireToken, (req, res) => {
  try {
    res.json(fixWorkflow.approve(req.params.sessionId));
  } catch (err) {
    res.status(400).json({ detail: err.message });
  }
});

app.post("/api/fix-sessions/:sessionId/verify", requireToken, (req, res) => {
  try {
    res.json(fixWorkflow.verify(req.params.sessionId));
  } catch (err) {
    res.status(400).json({ detail: err.message });
  }
});

app.post("/api/fix-sessions/:sessionId/rereview", requireToken, (req, res) => {
  try {
    res.json(fixWorkflow.rereview(req.params.sessionId));
  } catch (err) {
    res.status(400).json({ detail: err.message });
  }
});

app.post("/api/fix-sessions/:sessionId/apply", requireToken, (req, res) => {
  try {
    res.json(fixWorkflow.apply(req.params.sessionId, getSettings()));
  } catch (err) {
    res.status(400).json({ detail: err.message });
  }
});

app.post("/api/fix-sessions/:sessionId/discard", requireToken, (req, res) => {
  try {
    res.json(fixWorkflow.discard(req.params.sessionId));
  } catch (err) {
    res.status(400).json({ detail: err.message });
  }
});

if (fs.existsSync(WEB_DIST)) {
  app.use(express.static(WEB_DIST));
}

app.use((req, res) => {
  if (req.path.startsWith("/api/")) {
    return res.status(404).json({ detail: "Not found" });
  }
  const indexFile = fs.existsSync(WEB_DIST_INDEX)
    ? WEB_DIST_INDEX
    : path.join(WEB_ROOT, "index.html");
  return res.sendFile(indexFile);
});

app.listen(PORT, HOST, () => {
  console.log(`Trishul server listening on http://${HOST}:${PORT}`);
});
