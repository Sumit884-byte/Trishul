import fs from "node:fs";
import path from "node:path";
import {
  getSettings,
  isWithinRoot,
  loadReviewConfig,
  matchesIgnore,
  resolveRepository,
  routeReviewSource,
} from "./config.js";
import { DiffParser, withoutPaths } from "./diff.js";
import { buildAgents, DOC_SUFFIXES } from "./agents.js";
import { GitHubClient } from "./github.js";
import {
  analyzeRepository,
  attachCodeContext,
  buildImpactMap,
  buildOrchestration,
  buildWalkthrough,
  calculateReadiness,
  gatherCI,
  mergeFindings,
  planAgents,
  publicRepository,
  readLens,
  verifyFindings,
} from "./review.js";

const SEVERITY_RANK = { high: 0, medium: 1, low: 2 };

function applyIgnores(change, patterns) {
  const ignored = change.files
    .filter((item) => matchesIgnore(item.path, patterns))
    .map((item) => item.path);
  if (!ignored.length) return { change, ignored: [] };
  const skipped = new Set(ignored);
  const files = change.files.filter((item) => !skipped.has(item.path));
  return {
    change: {
      ...change,
      files,
      patch: withoutPaths(change.patch, skipped),
      additions: files.reduce((sum, item) => sum + item.additions, 0),
      deletions: files.reduce((sum, item) => sum + item.deletions, 0),
    },
    ignored,
  };
}

function readLocalDoc(root, relative) {
  const resolved = path.resolve(root, relative);
  if (!isWithinRoot(resolved, root)) return null;
  try {
    const stat = fs.statSync(resolved);
    if (!stat.isFile() || stat.size > 200_000) return null;
    return fs.readFileSync(resolved, "utf8");
  } catch {
    return null;
  }
}

export class ReviewOrchestrator {
  constructor() {
    this.parser = new DiffParser();
    this.github = new GitHubClient();
  }

  failed(repository, source, errors, limit, change = null) {
    return {
      repository: publicRepository(repository, limit),
      change: change || {
        source,
        files: [],
        additions: 0,
        deletions: 0,
        truncated: false,
      },
      status: "failed",
      findings: [],
      agents: [],
      errors,
      verification: null,
      github: null,
      walkthrough: null,
      orchestration: null,
      peers: [],
      brief: null,
      lens: null,
      readiness: null,
      impact: null,
      policy: null,
      model: null,
    };
  }

  async loadDocuments(change, target, snapshot) {
    const documents = { ...(change.documents || {}) };
    for (const item of change.files) {
      const ext = path.posix.extname(item.path).toLowerCase();
      if (!DOC_SUFFIXES.has(ext) || item.additions <= 0) continue;
      if (item.path in documents) continue;
      let text = target ? readLocalDoc(target, item.path) : null;
      if (text === null && snapshot) {
        try {
          text = await this.github.fetchText(snapshot, item.path);
        } catch {
          text = null;
        }
      }
      if (text !== null) documents[item.path] = text;
    }
    return { ...change, documents };
  }

  async review(request) {
    const settings = getSettings();
    const routed = routeReviewSource(
      request.repository_path,
      request.pull_request
    );
    const diffSource = request.diff_source || "working";
    const target = resolveRepository(routed.repositoryPath, settings);
    let repository = analyzeRepository(target);
    let snapshot = null;
    let change;

    if (routed.codebase) {
      try {
        const loaded = await this.github.loadCodebase(routed.codebase);
        change = loaded.change;
        repository = loaded.summary;
        snapshot = {
          repository: routed.codebase,
          number: 0,
          url: `https://github.com/${routed.codebase}`,
          commit: loaded.commit,
          headRef: repository.branch,
          change,
          summary: repository,
        };
      } catch (err) {
        return this.failed(
          repository,
          diffSource,
          [err.message],
          settings.maxContextFiles
        );
      }
    } else if (routed.pullRequest && routed.pullRequest.trim()) {
      try {
        snapshot = await this.github.load(routed.pullRequest.trim(), settings);
        change = snapshot.change;
        repository = snapshot.summary;
      } catch (err) {
        return this.failed(
          repository,
          diffSource,
          [err.message],
          settings.maxContextFiles
        );
      }
    } else {
      try {
        change = this.parser.parse(target, diffSource, request.commit_range);
      } catch (err) {
        return this.failed(
          repository,
          diffSource,
          [err.message],
          settings.maxContextFiles
        );
      }
    }

    let config;
    try {
      config = loadReviewConfig(target);
    } catch (err) {
      return this.failed(
        repository,
        change.source,
        [err.message],
        settings.maxContextFiles,
        change
      );
    }

    const ignoredResult = applyIgnores(change, config.ignore);
    change = await this.loadDocuments(ignoredResult.change, target, snapshot);

    const agents = buildAgents(config.large_change);
    const assignments = planAgents(agents, change);
    const selected = agents.filter((_, idx) => assignments[idx].selected);

    const rawResults = await Promise.allSettled(
      selected.map((agent) => agent.review(repository, change))
    );
    let findings = [];
    const errors = [];
    const successful = [];
    rawResults.forEach((result, idx) => {
      const agent = selected[idx];
      if (result.status === "rejected") {
        errors.push(`${agent.name}: ${result.reason?.message || result.reason}`);
      } else {
        successful.push(agent.name);
        for (const item of result.value) {
          findings.push({ ...item, agent: agent.name });
        }
      }
    });

    const verifiedResult = verifyFindings(findings, change);
    const mergedResult = mergeFindings(verifiedResult.kept);
    let verified = attachCodeContext(target, mergedResult.findings);
    let reported =
      config.profile === "chill"
        ? verified.filter((f) => f.severity === "high")
        : verified;
    reported = reported.map((item) => ({
      ...item,
      nit: item.severity === "low" && config.profile !== "assertive",
    }));

    const walkthrough = buildWalkthrough(
      change,
      verified,
      ignoredResult.ignored,
      config.profile
    );
    const brief = await gatherCI(
      snapshot ? null : target,
      change,
      snapshot,
      this.github,
      reported
    );
    let lens = null;
    try {
      lens = readLens(snapshot ? null : target, change, brief);
    } catch (err) {
      errors.push(`Review lens: ${err.message}`);
    }
    const orchestration = buildOrchestration(
      assignments,
      reported,
      mergedResult.merged
    );
    if (change.truncated) {
      errors.push("Diff patch was truncated before review.");
    }
    reported.sort(
      (a, b) =>
        SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] ||
        b.confidence - a.confidence
    );

    const status =
      !errors.length || errors.every((m) => m.startsWith("Diff patch"))
        ? "completed"
        : reported.length || successful.length
          ? "partial"
          : "failed";
    const readiness = calculateReadiness(
      reported,
      verifiedResult.verification,
      errors,
      config.block_merge_on
    );

    const { patch: _patch, documents: _documents, ...publicChange } = change;
    return {
      repository: publicRepository(repository, settings.maxContextFiles),
      change: publicChange,
      status,
      findings: reported,
      agents: selected.map((a) => a.name),
      errors,
      verification: verifiedResult.verification,
      github: null,
      walkthrough,
      orchestration,
      peers: [],
      brief,
      lens,
      readiness,
      impact: buildImpactMap(repository, change),
      policy: {
        profile: config.profile,
        ignored_patterns: [...config.ignore],
        block_merge_on: [...config.block_merge_on],
        critical_paths: [...config.critical_paths],
        large_change: config.large_change,
      },
      model: {
        provider: "Trishul deterministic engine",
        model: "mock",
        mode: request.model_mode === "nemotron" ? "nemotron" : "auto",
      },
    };
  }
}
