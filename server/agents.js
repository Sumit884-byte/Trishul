import path from "node:path";
import { addedLines } from "./diff.js";

const PY = new Set([".py"]);
const JS = new Set([".js", ".jsx", ".ts", ".tsx"]);
const CODE = new Set([...PY, ...JS, ".go", ".rb", ".java", ".php", ".rs"]);
const AUTH_FILE_RE =
  /(^|\/)(auth|authorization|permissions|access)([-_.][^/]*)?\.py$/i;
export const DOC_SUFFIXES = new Set([".md", ".mdx", ".rst"]);
const DEFAULT_LARGE_CHANGE = 300;

function extLower(filePath) {
  return path.posix.extname(filePath || "").toLowerCase();
}

function suggestBareExcept(text) {
  const match = text.match(/^(\s*)except\s*:\s*$/);
  return match ? `${match[1]}except Exception as error:` : null;
}

function suggestYamlLoad(text) {
  return text.includes("yaml.load(")
    ? text.replace("yaml.load(", "yaml.safe_load(")
    : null;
}

function suggestInnerHtml(text) {
  return text.includes(".innerHTML")
    ? text.replace(".innerHTML", ".textContent")
    : null;
}

function suggestVerifyTrue(text) {
  return /verify\s*=\s*False/.test(text)
    ? text.replace(/verify\s*=\s*False/, "verify=True")
    : null;
}

const BUG_RULES = [
  {
    pattern: /^\s*except\s*:/,
    severity: "high",
    category: "bug",
    title: "Bare except swallows all errors",
    description:
      "A bare except catches BaseException, including KeyboardInterrupt and SystemExit, and hides the real failure.",
    suggested_fix:
      "Catch the specific exception type, then log it or re-raise it.",
    confidence: 0.9,
    suffixes: PY,
    suggest: suggestBareExcept,
  },
  {
    pattern: /except\b[^:\n]*:\s*(?:pass|\.\.\.)\s*(?:#.*)?$/,
    severity: "medium",
    category: "bug",
    title: "Exception handler discards the error",
    description:
      "This handler ignores the exception, so callers cannot tell that the operation failed.",
    suggested_fix:
      "Log the exception or narrow the handler and return an explicit error.",
    confidence: 0.8,
    suffixes: PY,
  },
  {
    pattern: /def\s+\w+\([^)]*=\s*(?:\[\]|\{\}|\bset\(\))/,
    severity: "medium",
    category: "bug",
    title: "Mutable default argument",
    description:
      "A list, dict, or set default is created once and reused across calls.",
    suggested_fix:
      "Use None as the default and create a new list, dict, or set inside the function.",
    confidence: 0.86,
    suffixes: PY,
  },
];

const SECURITY_RULES = [
  {
    pattern: /^\s*return\s+True\s*$/,
    severity: "high",
    category: "security",
    title: "Authorization helper grants access unconditionally",
    description:
      "This authorization helper returns True without checking the requested resource or user permissions.",
    suggested_fix:
      "Require the authenticated user to satisfy the resource-specific authorization check.",
    confidence: 0.86,
    suffixes: PY,
    filenamePattern: AUTH_FILE_RE,
  },
  {
    pattern: /\beval\s*\(/,
    severity: "high",
    category: "security",
    title: "Dynamic code execution via eval",
    description: "eval executes arbitrary code from its argument.",
    suggested_fix:
      "Parse structured data with json.loads or ast.literal_eval, and reject code input.",
    confidence: 0.92,
    suffixes: PY,
  },
  {
    pattern: /\bexec\s*\(/,
    severity: "high",
    category: "security",
    title: "Dynamic code execution via exec",
    description: "exec runs arbitrary Python statements.",
    suggested_fix:
      "Remove exec and call an explicit function instead of compiling input.",
    confidence: 0.92,
    suffixes: PY,
  },
  {
    pattern: /shell\s*=\s*True/,
    severity: "high",
    category: "security",
    title: "Shell command enabled",
    description:
      "shell=True runs the command through a shell, so untrusted input can change the command.",
    suggested_fix:
      "Pass the command as an argument list and keep shell=False.",
    confidence: 0.9,
    suffixes: CODE,
  },
  {
    pattern: /\bos\.system\s*\(/,
    severity: "high",
    category: "security",
    title: "Shell command via os.system",
    description: "os.system passes the string to the shell.",
    suggested_fix: "Use subprocess.run with an argument list and shell=False.",
    confidence: 0.9,
    suffixes: PY,
  },
  {
    pattern: /pickle\.loads?\s*\(/,
    severity: "high",
    category: "security",
    title: "Untrusted pickle deserialization",
    description: "pickle.load can execute code embedded in the payload.",
    suggested_fix:
      "Load JSON or another format that does not construct objects from the stream.",
    confidence: 0.88,
    suffixes: PY,
  },
  {
    pattern: /yaml\.load\s*\(/,
    severity: "medium",
    category: "security",
    title: "Unsafe YAML loader",
    description:
      "yaml.load defaults to a loader that can construct arbitrary objects.",
    suggested_fix: "Call yaml.safe_load, or pass SafeLoader explicitly.",
    confidence: 0.84,
    suffixes: PY,
    suggest: suggestYamlLoad,
  },
  {
    pattern:
      /\b[\w.]*(?:password|api_key|secret|token)\b\s*=\s*['"][^'"]{8,}['"]/i,
    severity: "high",
    category: "security",
    title: "Hardcoded credential",
    description: "A secret is assigned from a string literal in source.",
    suggested_fix:
      "Read the value from the environment or a secret store and rotate this credential.",
    confidence: 0.78,
    suffixes: CODE,
  },
  {
    pattern:
      /\.execute\(\s*f['"]|\.execute\(\s*['"][^'"]*\{|\.execute\(\s*[^)\n]*\+/,
    severity: "high",
    category: "security",
    title: "SQL query built from formatted input",
    description:
      "The query string is assembled with an f-string, interpolation, or concatenation.",
    suggested_fix:
      "Use a parameterized query and pass values separately from the SQL text.",
    confidence: 0.8,
    suffixes: CODE,
  },
  {
    pattern: /\.innerHTML\s*=/,
    severity: "high",
    category: "security",
    title: "HTML inserted from a string",
    description:
      "Assigning innerHTML parses the string as HTML and can run injected markup.",
    suggested_fix: "Use textContent, or create elements and set their text.",
    confidence: 0.86,
    suffixes: JS,
    suggest: suggestInnerHtml,
  },
  {
    pattern: /dangerouslySetInnerHTML/,
    severity: "medium",
    category: "security",
    title: "Unsanitized HTML injection point",
    description: "dangerouslySetInnerHTML renders raw markup.",
    suggested_fix:
      "Render text, or sanitize the HTML with a reviewed allowlist before using this prop.",
    confidence: 0.8,
    suffixes: JS,
  },
  {
    pattern: /verify\s*=\s*False/,
    severity: "medium",
    category: "security",
    title: "TLS certificate verification disabled",
    description:
      "verify=False accepts any certificate, so the connection can be intercepted.",
    suggested_fix:
      "Leave certificate verification on and pin or install the expected certificate if needed.",
    confidence: 0.9,
    suffixes: PY,
    suggest: suggestVerifyTrue,
  },
];

const PERFORMANCE_RULES = [
  {
    pattern: /\btime\.sleep\s*\(/,
    severity: "medium",
    category: "performance",
    title: "Blocking sleep inside a loop",
    description: "time.sleep blocks the worker on every iteration.",
    suggested_fix:
      "Wait on the real I/O event, or move the delay outside the per-item loop.",
    confidence: 0.74,
    suffixes: PY,
    inLoop: true,
  },
  {
    pattern: /\b(?:requests|httpx)\.(?:get|post|put|patch|delete)\s*\(/,
    severity: "medium",
    category: "performance",
    title: "Sequential network call inside a loop",
    description:
      "Each iteration waits for its own HTTP call before the next one starts.",
    suggested_fix:
      "Batch the work or issue the requests concurrently with a bounded client.",
    confidence: 0.7,
    suffixes: PY,
    inLoop: true,
  },
  {
    pattern: /\.(?:execute|query)\s*\(/,
    severity: "medium",
    category: "performance",
    title: "Query inside a loop",
    description: "This loop issues a separate query for each item.",
    suggested_fix:
      "Load the needed rows with one query, then match them in memory.",
    confidence: 0.62,
    suffixes: CODE,
    inLoop: true,
  },
];

function isComment(text) {
  const stripped = text.trimStart();
  return stripped.startsWith("#") || stripped.startsWith("//");
}

function findingsFor(change, rules) {
  const findings = [];
  const seen = new Set();
  for (const line of addedLines(change.patch)) {
    if (isComment(line.text)) continue;
    const suffix = extLower(line.path);
    for (const rule of rules) {
      if (!rule.suffixes.has(suffix)) continue;
      if (
        rule.filenamePattern &&
        !rule.filenamePattern.test(line.path.replace(/\\/g, "/"))
      ) {
        continue;
      }
      if (rule.inLoop && !line.inLoop) continue;
      if (!rule.pattern.test(line.text)) continue;
      const key = `${rule.title}:${line.path}:${line.line}`;
      if (seen.has(key)) continue;
      seen.add(key);
      findings.push({
        severity: rule.severity,
        category: rule.category,
        file: line.path,
        line: line.line,
        title: rule.title,
        description: rule.description,
        evidence: `Added line ${line.line}: ${line.text.trim()}`,
        confidence: rule.confidence,
        suggested_fix: rule.suggested_fix,
        requires_human_review: true,
        agent: "",
        suggestion: rule.suggest ? rule.suggest(line.text) : null,
        nit: false,
        code_context: null,
        evidence_query: null,
      });
    }
  }
  return findings;
}

function ruleSuffixes(rules) {
  const out = new Set();
  for (const rule of rules) {
    for (const s of rule.suffixes) out.add(s);
  }
  return out;
}

function changedSuffixes(change) {
  const out = new Set();
  for (const item of change.files) out.add(extLower(item.path));
  for (const line of addedLines(change.patch)) out.add(extLower(line.path));
  return out;
}

function covers(change, rules) {
  const suffixes = ruleSuffixes(rules);
  for (const s of changedSuffixes(change)) {
    if (suffixes.has(s)) return true;
  }
  return false;
}

export function isTestPath(filePath) {
  const name = path.posix.basename(filePath);
  const lowered = name.toLowerCase();
  return (
    name.startsWith("test_") ||
    [
      "_test.py",
      "_test.go",
      "_test.rs",
      "_spec.rb",
      ".test.js",
      ".test.ts",
      ".test.tsx",
      ".spec.js",
      ".spec.ts",
      ".spec.tsx",
      "test.java",
      "tests.java",
      "test.php",
    ].some((end) => lowered.endsWith(end)) ||
    `/${filePath}`.includes("/tests/") ||
    `/${filePath}`.includes("/test/") ||
    filePath.startsWith("tests/") ||
    filePath.startsWith("test/")
  );
}

const INLINE_TEST_RE =
  /#\[\s*(?:[\w:]+::)?test\s*\]|#\[\s*cfg\(\s*test\s*\)\s*\]|\bfunc\s+Test[A-Z_]|\bdef\s+test_/;

function sourceChanges(change) {
  return change.files.filter(
    (item) =>
      item.additions > 0 && CODE.has(extLower(item.path)) && !isTestPath(item.path)
  );
}

function diffUpdatesTests(change) {
  if (change.files.some((item) => isTestPath(item.path))) return true;
  return addedLines(change.patch).some((line) => INLINE_TEST_RE.test(line.text));
}

function firstAddedLine(patch, filePath) {
  const match = addedLines(patch).find((line) => line.path === filePath);
  return match ? match.line : 1;
}

const STOP = new Set([
  "this", "that", "with", "from", "only", "when", "have", "been", "will", "your",
  "they", "them", "than", "then", "into", "over", "under", "also", "such", "same",
  "other", "these", "those", "there", "here", "where", "which", "while", "using",
  "used", "does", "each", "both", "more", "most", "some", "very", "just", "like",
  "make", "made", "need", "needed", "must", "requires", "required", "their",
  "about", "after", "before", "between", "through", "without", "should", "would",
  "could", "still", "even", "file", "line", "page", "text",
]);
const REQUIRE_RE = /\b(required|requires|must|needed)\b/i;
const WORD_RE = /[A-Za-z][A-Za-z0-9-]{3,}/g;
const LINK_RE = /\[[^\]]*\]\((?<target><[^>]*>|[^)\s]*)/g;
const HEADING_RE = /^#{1,6}\s+(?<title>.+?)\s*$/gm;

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function terms(text) {
  const out = new Set();
  for (const match of text.matchAll(WORD_RE)) {
    const w = match[0].toLowerCase();
    if (!STOP.has(w)) out.add(w);
  }
  return out;
}

function denies(text, term) {
  const escaped = escapeRegExp(term);
  const re = new RegExp(
    `\\b(no|without)\\s+${escaped}\\b|\\bnot\\b.{0,40}\\b${escaped}\\b`,
    "i"
  );
  return re.test(text);
}

function deniedTerms(text) {
  const out = new Set();
  for (const term of terms(text)) {
    if (denies(text, term)) out.add(term);
  }
  return out;
}

function requiredTerms(text) {
  if (!REQUIRE_RE.test(text)) return new Set();
  const denied = deniedTerms(text);
  const out = new Set();
  for (const term of terms(text)) {
    if (!denied.has(term)) out.add(term);
  }
  return out;
}

function requiresTerm(text, term) {
  if (!REQUIRE_RE.test(text)) return false;
  const re = new RegExp(`\\b${escapeRegExp(term)}\\b`, "i");
  return re.test(text) && !denies(text, term);
}

export function headingSlugs(documentText) {
  const slugs = new Set();
  for (const match of (documentText || "").matchAll(HEADING_RE)) {
    const title = match.groups.title.toLowerCase().replace(/[^\w\s-]/g, "");
    const slug = title.replace(/\s+/g, "-").replace(/^-+|-+$/g, "");
    if (slug) slugs.add(slug);
  }
  return slugs;
}

function otherLines(documentText, added) {
  let skipped = false;
  const others = [];
  for (const raw of documentText.split(/\r?\n/)) {
    if (!skipped && raw.trim() === added.trim()) {
      skipped = true;
      continue;
    }
    others.push(raw);
  }
  return others;
}

function docConflict(line, term, other, required) {
  return {
    severity: "medium",
    category: "documentation",
    file: line.path,
    line: line.line,
    title: `Documentation contradicts itself about ${term}`,
    description: required
      ? `This added line says ${term} is required, but the same file still denies it.`
      : `This added line denies ${term}, but the same file still says it is required.`,
    evidence: `Added line ${line.line}: ${line.text.trim()}\nElsewhere: ${other.trim()}`,
    confidence: 0.66,
    suggested_fix: required
      ? `Update the other mention so the page agrees that ${term} is required.`
      : `Update the other mention so the page agrees that ${term} is not required.`,
    requires_human_review: true,
    agent: "",
    suggestion: null,
    nit: false,
    code_context: null,
    evidence_query: null,
  };
}

function linkFinding(line, label, description) {
  return {
    severity: "medium",
    category: "documentation",
    file: line.path,
    line: line.line,
    title: "Broken documentation link",
    description,
    evidence: `Added line ${line.line}: ${line.text.trim()}`,
    confidence: 0.8,
    suggested_fix: `Point the link at a real heading, or remove the ${label} target.`,
    requires_human_review: true,
    agent: "",
    suggestion: null,
    nit: false,
    code_context: null,
    evidence_query: null,
  };
}

function checkContradictions(line, documentText) {
  if (!documentText) return [];
  const others = otherLines(documentText, line.text);
  const findings = [];
  for (const term of requiredTerms(line.text)) {
    const conflicting = others.find((other) => denies(other, term));
    if (conflicting) findings.push(docConflict(line, term, conflicting, true));
  }
  for (const term of deniedTerms(line.text)) {
    const conflicting = others.find((other) => requiresTerm(other, term));
    if (conflicting) findings.push(docConflict(line, term, conflicting, false));
  }
  return findings;
}

function checkBrokenLinks(line, documentText) {
  const findings = [];
  const slugs = documentText ? headingSlugs(documentText) : new Set();
  for (const match of line.text.matchAll(LINK_RE)) {
    let target = (match.groups?.target || "").trim();
    if (target.startsWith("<") && target.endsWith(">")) {
      target = target.slice(1, -1).trim();
    }
    const lower = target.toLowerCase();
    if (
      lower.startsWith("http://") ||
      lower.startsWith("https://") ||
      lower.startsWith("mailto:")
    ) {
      continue;
    }
    if (!target || target === "#") {
      findings.push(
        linkFinding(
          line,
          "empty link",
          "This added line has a Markdown link with no target."
        )
      );
      continue;
    }
    if (!target.startsWith("#") || !documentText) continue;
    const anchor = target.slice(1).split(/\s+/)[0].toLowerCase();
    if (!slugs.has(anchor)) {
      findings.push(
        linkFinding(
          line,
          `#${anchor}`,
          `This added line links to #${anchor}, which is not a heading in the file.`
        )
      );
    }
  }
  return findings;
}

export function buildAgents(largeChange = DEFAULT_LARGE_CHANGE) {
  return [
    {
      name: "Bug Agent",
      assign(change) {
        return covers(change, BUG_RULES)
          ? [true, "Added lines use a language this agent checks for bugs"]
          : [false, "No added line uses a language this agent checks for bugs"];
      },
      async review(_repo, change) {
        return findingsFor(change, BUG_RULES);
      },
    },
    {
      name: "Security Agent",
      assign(change) {
        return covers(change, SECURITY_RULES)
          ? [
              true,
              "Added lines use a language this agent checks for security issues",
            ]
          : [
              false,
              "No added line uses a language this agent checks for security issues",
            ];
      },
      async review(_repo, change) {
        return findingsFor(change, SECURITY_RULES);
      },
    },
    {
      name: "Performance Agent",
      assign(change) {
        const suffixes = ruleSuffixes(PERFORMANCE_RULES);
        const match = addedLines(change.patch).some(
          (line) => line.inLoop && suffixes.has(extLower(line.path))
        );
        return match
          ? [true, "An added line inside a loop matches the performance checks"]
          : [
              false,
              "No added line inside a loop matches the performance checks",
            ];
      },
      async review(_repo, change) {
        return findingsFor(change, PERFORMANCE_RULES);
      },
    },
    {
      name: "Maintainability Agent",
      largeChange,
      assign(change) {
        const large = change.files.filter(
          (item) => item.additions >= this.largeChange
        );
        return large.length
          ? [true, "A changed file adds enough lines to review its size"]
          : [false, `No changed file adds ${this.largeChange} or more lines`];
      },
      async review(_repo, change) {
        return change.files
          .filter((item) => item.additions >= this.largeChange)
          .map((changed) => ({
            severity: "low",
            category: "maintainability",
            file: changed.path,
            line: firstAddedLine(change.patch, changed.path),
            title: "Very large change in one file",
            description: `${changed.path} adds ${changed.additions} lines in this diff, which is hard to review as a single change.`,
            evidence: `${changed.additions} added lines in ${changed.path}.`,
            confidence: 0.55,
            suggested_fix:
              "Split the change into smaller commits or extract the new behavior into a focused module.",
            requires_human_review: true,
            agent: "",
            suggestion: null,
            nit: false,
            code_context: null,
            evidence_query: null,
          }));
      },
    },
    {
      name: "Test Agent",
      assign(change) {
        if (!sourceChanges(change).length) {
          return [false, "No source file with additions is in this diff"];
        }
        if (diffUpdatesTests(change)) {
          return [false, "This diff already adds or updates a test"];
        }
        return [true, "Source changed and the diff does not include a test"];
      },
      async review(_repo, change) {
        const sources = sourceChanges(change);
        if (!sources.length || diffUpdatesTests(change)) return [];
        return sources.map((item) => ({
          severity: "medium",
          category: "test",
          file: item.path,
          line: firstAddedLine(change.patch, item.path),
          title: "Changed source has no test update",
          description: `This diff adds source code in ${item.path} and does not add or update a test file.`,
          evidence: `Added source file: ${item.path}.`,
          confidence: 0.72,
          suggested_fix:
            "Add or update a regression test that fails before the fix and passes after it.",
          requires_human_review: true,
          agent: "",
          suggestion: null,
          nit: false,
          code_context: null,
          evidence_query: null,
        }));
      },
    },
    {
      name: "Docs Agent",
      assign(change) {
        const hasDoc = addedLines(change.patch).some((line) =>
          DOC_SUFFIXES.has(extLower(line.path))
        );
        return hasDoc
          ? [true, "Added lines are documentation"]
          : [false, "No added line is documentation"];
      },
      async review(_repo, change) {
        const findings = [];
        const seen = new Set();
        for (const line of addedLines(change.patch)) {
          if (!DOC_SUFFIXES.has(extLower(line.path))) continue;
          const documentText = (change.documents || {})[line.path] || "";
          for (const finding of [
            ...checkContradictions(line, documentText),
            ...checkBrokenLinks(line, documentText),
          ]) {
            const key = `${finding.file}:${finding.line}:${finding.title}`;
            if (seen.has(key)) continue;
            seen.add(key);
            findings.push(finding);
          }
        }
        return findings;
      },
    },
  ];
}
