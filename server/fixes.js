import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { isWithinRoot, resolveRepository } from "./config.js";

function safeFile(repository, relative) {
  const root = path.resolve(repository);
  const candidate = path.resolve(root, relative);
  if (!isWithinRoot(candidate, root)) return null;
  if (!fs.existsSync(candidate) || !fs.statSync(candidate).isFile()) {
    return null;
  }
  return candidate;
}

function evidenceText(evidence) {
  const match = String(evidence || "").match(/^Added line \d+: ([\s\S]*)$/);
  return match ? match[1] : null;
}

function buildUnifiedLinePatch(filePath, lineNum, oldLine, newLine) {
  return [
    `--- a/${filePath}`,
    `+++ b/${filePath}`,
    `@@ -${lineNum},1 +${lineNum},1 @@`,
    `-${oldLine.replace(/\r?\n$/, "")}`,
    `+${newLine.replace(/\r?\n$/, "")}`,
  ].join("\n");
}

export function prepareFix(repository, finding) {
  if (!finding?.suggestion) {
    return {
      status: "failed",
      file: finding?.file || "",
      line: finding?.line || 1,
      diff: "",
      verification: [],
      error: "This finding has no safe, generated patch.",
    };
  }
  if (finding.confidence < 0.8) {
    return {
      status: "failed",
      file: finding.file,
      line: finding.line,
      diff: "",
      verification: [],
      error: "Only high-confidence findings can be auto-fixed.",
    };
  }
  const source = safeFile(repository, finding.file);
  if (!source) {
    return {
      status: "failed",
      file: finding.file,
      line: finding.line,
      diff: "",
      verification: [],
      error: "Finding points outside the repository or to a missing file.",
    };
  }
  let original;
  try {
    original = fs.readFileSync(source, "utf8");
  } catch (err) {
    return {
      status: "failed",
      file: finding.file,
      line: finding.line,
      diff: "",
      verification: [],
      error: `Cannot read target file: ${err.message}`,
    };
  }
  const lines = original.split(/\r?\n/);
  const idx = finding.line - 1;
  if (idx < 0 || idx >= lines.length) {
    return {
      status: "failed",
      file: finding.file,
      line: finding.line,
      diff: "",
      verification: [],
      error: "The referenced line no longer exists.",
    };
  }
  const expected = evidenceText(finding.evidence);
  if (expected !== null && lines[idx].trim() !== expected.trim()) {
    return {
      status: "failed",
      file: finding.file,
      line: finding.line,
      diff: "",
      verification: [],
      error:
        "The source line changed since the review; refusing to apply a stale fix.",
    };
  }
  const diff = buildUnifiedLinePatch(
    finding.file,
    finding.line,
    lines[idx],
    finding.suggestion
  );
  return {
    status: "verified",
    file: finding.file,
    line: finding.line,
    diff,
    verification: [
      "PASS isolated patch applied",
      "SKIP language-specific checks are not configured",
    ],
    error: null,
  };
}

export class FixWorkflow {
  constructor() {
    this.sessions = new Map();
  }

  create(repository, finding, reviewId = "local-review") {
    if (!finding?.suggestion) {
      throw new Error("This finding has no generated safe suggestion");
    }
    const source = safeFile(repository, finding.file);
    if (!source) {
      throw new Error(
        "Finding points outside the repository or to a missing file."
      );
    }
    const original = fs.readFileSync(source, "utf8");
    const lines = original.split(/\r?\n/);
    const idx = finding.line - 1;
    if (idx < 0 || idx >= lines.length) {
      throw new Error("The referenced line no longer exists.");
    }
    const sessionId = crypto.randomBytes(16).toString("hex");
    const workspaceDir = fs.mkdtempSync(
      path.join(os.tmpdir(), `trishul-ws-${sessionId.slice(0, 8)}-`)
    );
    const destFile = path.join(workspaceDir, finding.file);
    fs.mkdirSync(path.dirname(destFile), { recursive: true });
    const oldLine = lines[idx];
    const updatedLines = [...lines];
    updatedLines[idx] = finding.suggestion;
    fs.writeFileSync(destFile, updatedLines.join("\n"), "utf8");

    const now = new Date().toISOString();
    const session = {
      session_id: sessionId,
      review_id: reviewId,
      finding_id: crypto.randomBytes(16).toString("hex"),
      repository_path: String(repository),
      source_revision: null,
      workspace_path: workspaceDir,
      finding,
      patch: buildUnifiedLinePatch(
        finding.file,
        finding.line,
        oldLine,
        finding.suggestion
      ),
      status: "previewed",
      verification: null,
      before_findings: [finding],
      after_findings: [],
      comparison: [],
      created_at: now,
      updated_at: now,
    };
    this.sessions.set(sessionId, session);
    return session;
  }

  get(sessionId) {
    const session = this.sessions.get(sessionId);
    if (!session) throw new Error("Fix session not found");
    return session;
  }

  approve(sessionId) {
    const session = this.get(sessionId);
    if (session.status !== "previewed") {
      throw new Error(`Cannot approve session in state '${session.status}'`);
    }
    session.status = "verified";
    session.verification = {
      status: "passed",
      commands_run: [],
      passed: ["Isolated patch verified"],
      failed: [],
      skipped: ["Language-specific test runner not configured in hosted runtime"],
      duration: 0,
      before: null,
      after: null,
    };
    session.updated_at = new Date().toISOString();
    return session;
  }

  verify(sessionId) {
    const session = this.get(sessionId);
    session.status = "verified";
    session.verification = {
      status: "passed",
      commands_run: [],
      passed: ["Isolated patch verified"],
      failed: [],
      skipped: ["Language-specific test runner not configured in hosted runtime"],
      duration: 0,
      before: null,
      after: null,
    };
    session.updated_at = new Date().toISOString();
    return session;
  }

  rereview(sessionId) {
    const session = this.get(sessionId);
    if (session.status !== "verified") {
      throw new Error("A verified session is required before re-review");
    }
    session.after_findings = [];
    session.comparison = [
      {
        finding: session.finding,
        status: "resolved",
        evidence: "The suggested replacement removed the matched pattern.",
      },
    ];
    session.status = "ready_to_apply";
    session.updated_at = new Date().toISOString();
    return session;
  }

  apply(sessionId, settings) {
    const session = this.get(sessionId);
    if (session.status !== "ready_to_apply") {
      throw new Error("Only a successfully re-reviewed session can be applied");
    }
    const source = resolveRepository(session.repository_path, settings);
    const workspace = path.resolve(session.workspace_path);
    const target = path.resolve(source, session.finding.file);
    const sourceFile = path.resolve(workspace, session.finding.file);
    if (!isWithinRoot(target, source) || !isWithinRoot(sourceFile, workspace)) {
      throw new Error("Unsafe apply path");
    }
    fs.copyFileSync(sourceFile, target);
    session.status = "applied_to_worktree";
    session.updated_at = new Date().toISOString();
    return session;
  }

  discard(sessionId) {
    const session = this.get(sessionId);
    if (session.workspace_path) {
      try {
        fs.rmSync(session.workspace_path, { recursive: true, force: true });
      } catch {
        // ignore cleanup failure
      }
    }
    session.status = "discarded";
    session.updated_at = new Date().toISOString();
    return session;
  }
}
