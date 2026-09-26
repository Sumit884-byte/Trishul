from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re

from .diff import AddedLine, added_lines
from .schemas import ChangeSummary, Finding, RepositorySummary


class ReviewAgent(ABC):
    name: str

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        return True, "Named for this review"

    @abstractmethod
    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        raise NotImplementedError


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    severity: str
    category: str
    title: str
    description: str
    suggested_fix: str
    confidence: float
    suffixes: frozenset[str]
    in_loop: bool = False
    suggest: Callable[[str], str | None] | None = None
    filename_pattern: re.Pattern[str] | None = None


_PY = frozenset({".py"})
_JS = frozenset({".js", ".jsx", ".ts", ".tsx"})
_CODE = _PY | _JS | frozenset({".go", ".rb", ".java", ".php", ".rs"})
_AUTH_FILE = re.compile(
    r"(^|/)(auth|authorization|permissions|access)([-_.][^/]*)?\.py$",
    re.IGNORECASE,
)
_DEFAULT_LARGE_CHANGE = 300


def _rule(pattern: str, **kwargs) -> Rule:
    return Rule(re.compile(pattern), **kwargs)


def _suggest_bare_except(text: str) -> str | None:
    match = re.match(r"^(\s*)except\s*:\s*$", text)
    if not match:
        return None
    return f"{match.group(1)}except Exception as error:"


def _suggest_yaml_load(text: str) -> str | None:
    if "yaml.load(" not in text:
        return None
    return text.replace("yaml.load(", "yaml.safe_load(", 1)


def _suggest_inner_html(text: str) -> str | None:
    if ".innerHTML" not in text:
        return None
    return text.replace(".innerHTML", ".textContent", 1)


def _suggest_verify_true(text: str) -> str | None:
    if not re.search(r"verify\s*=\s*False", text):
        return None
    return re.sub(r"verify\s*=\s*False", "verify=True", text, count=1)


BUG_RULES = [
    _rule(
        r"^\s*except\s*:",
        severity="high",
        category="bug",
        title="Bare except swallows all errors",
        description="A bare except catches BaseException, including KeyboardInterrupt and SystemExit, and hides the real failure.",
        suggested_fix="Catch the specific exception type, then log it or re-raise it.",
        confidence=0.9,
        suffixes=_PY,
        suggest=_suggest_bare_except,
    ),
    _rule(
        r"except\b[^:\n]*:\s*(?:pass|\.\.\.)\s*(?:#.*)?$",
        severity="medium",
        category="bug",
        title="Exception handler discards the error",
        description="This handler ignores the exception, so callers cannot tell that the operation failed.",
        suggested_fix="Log the exception or narrow the handler and return an explicit error.",
        confidence=0.8,
        suffixes=_PY,
    ),
    _rule(
        r"def\s+\w+\([^)]*=\s*(?:\[\]|\{\}|\bset\(\))",
        severity="medium",
        category="bug",
        title="Mutable default argument",
        description="A list, dict, or set default is created once and reused across calls.",
        suggested_fix="Use None as the default and create a new list, dict, or set inside the function.",
        confidence=0.86,
        suffixes=_PY,
    ),
]

SECURITY_RULES = [
    _rule(
        r"^\s*return\s+True\s*$",
        severity="high",
        category="security",
        title="Authorization helper grants access unconditionally",
        description="This authorization helper returns True without checking the requested resource or user permissions.",
        suggested_fix="Require the authenticated user to satisfy the resource-specific authorization check.",
        confidence=0.86,
        suffixes=_PY,
        filename_pattern=_AUTH_FILE,
    ),
    _rule(
        r"\beval\s*\(",
        severity="high",
        category="security",
        title="Dynamic code execution via eval",
        description="eval executes arbitrary Python from its argument.",
        suggested_fix="Parse structured data with json.loads or ast.literal_eval, and reject code input.",
        confidence=0.92,
        suffixes=_PY,
    ),
    _rule(
        r"\bexec\s*\(",
        severity="high",
        category="security",
        title="Dynamic code execution via exec",
        description="exec runs arbitrary Python statements.",
        suggested_fix="Remove exec and call an explicit function instead of compiling input.",
        confidence=0.92,
        suffixes=_PY,
    ),
    _rule(
        r"shell\s*=\s*True",
        severity="high",
        category="security",
        title="Shell command enabled",
        description="shell=True runs the command through a shell, so untrusted input can change the command.",
        suggested_fix="Pass the command as an argument list and keep shell=False.",
        confidence=0.9,
        suffixes=_CODE,
    ),
    _rule(
        r"\bos\.system\s*\(",
        severity="high",
        category="security",
        title="Shell command via os.system",
        description="os.system passes the string to the shell.",
        suggested_fix="Use subprocess.run with an argument list and shell=False.",
        confidence=0.9,
        suffixes=_PY,
    ),
    _rule(
        r"pickle\.loads?\s*\(",
        severity="high",
        category="security",
        title="Untrusted pickle deserialization",
        description="pickle.load can execute code embedded in the payload.",
        suggested_fix="Load JSON or another format that does not construct objects from the stream.",
        confidence=0.88,
        suffixes=_PY,
    ),
    _rule(
        r"yaml\.load\s*\(",
        severity="medium",
        category="security",
        title="Unsafe YAML loader",
        description="yaml.load defaults to a loader that can construct arbitrary objects.",
        suggested_fix="Call yaml.safe_load, or pass SafeLoader explicitly.",
        confidence=0.84,
        suffixes=_PY,
        suggest=_suggest_yaml_load,
    ),
    _rule(
        r"(?i)\b[\w.]*(?:password|api_key|secret|token)\b\s*=\s*['\"][^'\"]{8,}['\"]",
        severity="high",
        category="security",
        title="Hardcoded credential",
        description="A secret is assigned from a string literal in source.",
        suggested_fix="Read the value from the environment or a secret store and rotate this credential.",
        confidence=0.78,
        suffixes=_CODE,
    ),
    _rule(
        r"\.execute\(\s*f['\"]|\.execute\(\s*['\"][^'\"]*\{|\.execute\(\s*[^)\n]*\+",
        severity="high",
        category="security",
        title="SQL query built from formatted input",
        description="The query string is assembled with an f-string, interpolation, or concatenation.",
        suggested_fix="Use a parameterized query and pass values separately from the SQL text.",
        confidence=0.8,
        suffixes=_CODE,
    ),
    _rule(
        r"\.innerHTML\s*=",
        severity="high",
        category="security",
        title="HTML inserted from a string",
        description="Assigning innerHTML parses the string as HTML and can run injected markup.",
        suggested_fix="Use textContent, or create elements and set their text.",
        confidence=0.86,
        suffixes=_JS,
        suggest=_suggest_inner_html,
    ),
    _rule(
        r"dangerouslySetInnerHTML",
        severity="medium",
        category="security",
        title="Unsanitized HTML injection point",
        description="dangerouslySetInnerHTML renders raw markup.",
        suggested_fix="Render text, or sanitize the HTML with a reviewed allowlist before using this prop.",
        confidence=0.8,
        suffixes=_JS,
    ),
    _rule(
        r"verify\s*=\s*False",
        severity="medium",
        category="security",
        title="TLS certificate verification disabled",
        description="verify=False accepts any certificate, so the connection can be intercepted.",
        suggested_fix="Leave certificate verification on and pin or install the expected certificate if needed.",
        confidence=0.9,
        suffixes=_PY,
        suggest=_suggest_verify_true,
    ),
]

PERFORMANCE_RULES = [
    _rule(
        r"\btime\.sleep\s*\(",
        severity="medium",
        category="performance",
        title="Blocking sleep inside a loop",
        description="time.sleep blocks the worker on every iteration.",
        suggested_fix="Wait on the real I/O event, or move the delay outside the per-item loop.",
        confidence=0.74,
        suffixes=_PY,
        in_loop=True,
    ),
    _rule(
        r"\b(?:requests|httpx)\.(?:get|post|put|patch|delete)\s*\(",
        severity="medium",
        category="performance",
        title="Sequential network call inside a loop",
        description="Each iteration waits for its own HTTP call before the next one starts.",
        suggested_fix="Batch the work or issue the requests concurrently with a bounded client.",
        confidence=0.7,
        suffixes=_PY,
        in_loop=True,
    ),
    _rule(
        r"\.(?:execute|query)\s*\(",
        severity="medium",
        category="performance",
        title="Query inside a loop",
        description="This loop issues a separate query for each item.",
        suggested_fix="Load the needed rows with one query, then match them in memory.",
        confidence=0.62,
        suffixes=_CODE,
        in_loop=True,
    ),
]

def _is_comment(text: str) -> bool:
    stripped = text.lstrip()
    return stripped.startswith("#") or stripped.startswith("//")


def _findings_for(change: ChangeSummary, rules: list[Rule]) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[tuple[str, str, int]] = set()
    for line in added_lines(change.patch):
        if _is_comment(line.text):
            continue
        suffix = Path(line.path).suffix.lower()
        for rule in rules:
            if suffix not in rule.suffixes:
                continue
            if rule.filename_pattern is not None and rule.filename_pattern.search(line.path.replace("\\", "/")) is None:
                continue
            if rule.in_loop and not line.in_loop:
                continue
            if not rule.pattern.search(line.text):
                continue
            key = (rule.title, line.path, line.line)
            if key in seen:
                continue
            seen.add(key)
            findings.append(_finding(rule, line))
    return findings


def _finding(rule: Rule, line: AddedLine) -> Finding:
    return Finding(
        severity=rule.severity,
        category=rule.category,
        file=line.path,
        line=line.line,
        title=rule.title,
        description=rule.description,
        evidence=f"Added line {line.line}: {line.text.strip()}",
        confidence=rule.confidence,
        suggested_fix=rule.suggested_fix,
        suggestion=rule.suggest(line.text) if rule.suggest else None,
    )


class BugAgent(ReviewAgent):
    name = "Bug Agent"

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        if _covers(change, BUG_RULES):
            return True, "Added lines use a language this agent checks for bugs"
        return False, "No added line uses a language this agent checks for bugs"

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        return _findings_for(change, BUG_RULES)


class SecurityAgent(ReviewAgent):
    name = "Security Agent"

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        if _covers(change, SECURITY_RULES):
            return True, "Added lines use a language this agent checks for security issues"
        return False, "No added line uses a language this agent checks for security issues"

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        return _findings_for(change, SECURITY_RULES)


class PerformanceAgent(ReviewAgent):
    name = "Performance Agent"

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        suffixes = _rule_suffixes(PERFORMANCE_RULES)
        if any(line.in_loop and Path(line.path).suffix.lower() in suffixes for line in added_lines(change.patch)):
            return True, "An added line inside a loop matches the performance checks"
        return False, "No added line inside a loop matches the performance checks"

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        return _findings_for(change, PERFORMANCE_RULES)


class MaintainabilityAgent(ReviewAgent):
    name = "Maintainability Agent"

    def __init__(self, large_change: int = _DEFAULT_LARGE_CHANGE):
        self.large_change = large_change

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        large = [item.path for item in change.files if item.additions >= self.large_change]
        if large:
            return True, "A changed file adds enough lines to review its size"
        return False, f"No changed file adds {self.large_change} or more lines"

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        findings = []
        for changed in change.files:
            if changed.additions < self.large_change:
                continue
            line = _first_added_line(change.patch, changed.path)
            findings.append(
                Finding(
                    severity="low",
                    category="maintainability",
                    file=changed.path,
                    line=line,
                    title="Very large change in one file",
                    description=f"{changed.path} adds {changed.additions} lines in this diff, which is hard to review as a single change.",
                    evidence=f"{changed.additions} added lines in {changed.path}.",
                    confidence=0.55,
                    suggested_fix="Split the change into smaller commits or extract the new behavior into a focused module.",
                )
            )
        return findings


class TestGapAgent(ReviewAgent):
    name = "Test Agent"

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        if not _source_changes(change):
            return False, "No source file with additions is in this diff"
        if _diff_updates_tests(change):
            return False, "This diff already adds or updates a test"
        return True, "Source changed and the diff does not include a test"

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        sources = _source_changes(change)
        if not sources or _diff_updates_tests(change):
            return []
        return [
            Finding(
                severity="medium",
                category="test",
                file=item.path,
                line=_first_added_line(change.patch, item.path),
                title="Changed source has no test update",
                description=f"This diff adds source code in {item.path} and does not add or update a test file.",
                evidence=f"Added source file: {item.path}.",
                confidence=0.72,
                suggested_fix="Add or update a regression test that fails before the fix and passes after it.",
            )
            for item in sources
        ]


def _rule_suffixes(rules: list[Rule]) -> set[str]:
    suffixes: set[str] = set()
    for rule in rules:
        suffixes.update(rule.suffixes)
    return suffixes


def _changed_suffixes(change: ChangeSummary) -> set[str]:
    suffixes = {Path(item.path).suffix.lower() for item in change.files}
    suffixes.update(Path(line.path).suffix.lower() for line in added_lines(change.patch))
    return suffixes


def _covers(change: ChangeSummary, rules: list[Rule]) -> bool:
    return bool(_changed_suffixes(change) & _rule_suffixes(rules))


def _source_changes(change: ChangeSummary) -> list:
    return [
        item
        for item in change.files
        if item.additions > 0 and Path(item.path).suffix.lower() in _CODE and not _is_test_path(item.path)
    ]


_INLINE_TEST = re.compile(
    r"#\[\s*(?:[\w:]+::)?test\s*\]|#\[\s*cfg\(\s*test\s*\)\s*\]|\bfunc\s+Test[A-Z_]|\bdef\s+test_"
)


def _diff_updates_tests(change: ChangeSummary) -> bool:
    if any(_is_test_path(item.path) for item in change.files):
        return True
    return any(_INLINE_TEST.search(line.text) for line in added_lines(change.patch))


def _is_test_path(path: str) -> bool:
    name = Path(path).name
    lowered = name.lower()
    return (
        name.startswith("test_")
        or lowered.endswith((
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
        ))
        or "/tests/" in f"/{path}"
        or "/test/" in f"/{path}"
        or path.startswith(("tests/", "test/"))
    )


DOC_SUFFIXES = frozenset({".md", ".mdx", ".rst"})
_STOP = frozenset({
    "this", "that", "with", "from", "only", "when", "have", "been", "will", "your",
    "they", "them", "than", "then", "into", "over", "under", "also", "such", "same",
    "other", "these", "those", "there", "here", "where", "which", "while", "using",
    "used", "does", "each", "both", "more", "most", "some", "very", "just", "like",
    "make", "made", "need", "needed", "must", "requires", "required", "their",
    "about", "after", "before", "between", "through", "without", "should", "would",
    "could", "still", "even", "file", "line", "page", "text",
})
_REQUIRE = re.compile(r"\b(required|requires|must|needed)\b", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9-]{3,}")
_LINK = re.compile(r"\[[^\]]*\]\((?P<target><[^>]*>|[^)\s]*)")
_HEADING = re.compile(r"^#{1,6}\s+(?P<title>.+?)\s*$", re.MULTILINE)


class DocsAgent(ReviewAgent):
    name = "Docs Agent"

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        if any(Path(line.path).suffix.lower() in DOC_SUFFIXES for line in added_lines(change.patch)):
            return True, "Added lines are documentation"
        return False, "No added line is documentation"

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[str, int, str]] = set()
        for line in added_lines(change.patch):
            if Path(line.path).suffix.lower() not in DOC_SUFFIXES:
                continue
            document = change.documents.get(line.path, "")
            for finding in (*_contradictions(line, document), *_broken_links(line, document)):
                key = (finding.file, finding.line, finding.title)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(finding)
        return findings


def _contradictions(line: AddedLine, document: str) -> list[Finding]:
    if not document:
        return []
    others = _other_lines(document, line.text)
    findings: list[Finding] = []
    for term in _required_terms(line.text):
        conflicting = next((other for other in others if _denies(other, term)), None)
        if conflicting:
            findings.append(_doc_conflict(line, term, conflicting, required=True))
    for term in _denied_terms(line.text):
        conflicting = next((other for other in others if _requires_term(other, term)), None)
        if conflicting:
            findings.append(_doc_conflict(line, term, conflicting, required=False))
    return findings


def _doc_conflict(line: AddedLine, term: str, other: str, required: bool) -> Finding:
    if required:
        description = f"This added line says {term} is required, but the same file still denies it."
        fix = f"Update the other mention so the page agrees that {term} is required."
    else:
        description = f"This added line denies {term}, but the same file still says it is required."
        fix = f"Update the other mention so the page agrees that {term} is not required."
    return Finding(
        severity="medium",
        category="documentation",
        file=line.path,
        line=line.line,
        title=f"Documentation contradicts itself about {term}",
        description=description,
        evidence=f"Added line {line.line}: {line.text.strip()}\nElsewhere: {other.strip()}",
        confidence=0.66,
        suggested_fix=fix,
    )


def _broken_links(line: AddedLine, document: str) -> list[Finding]:
    findings: list[Finding] = []
    slugs = _heading_slugs(document) if document else set()
    for match in _LINK.finditer(line.text):
        target = match.group("target").strip()
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1].strip()
        if target.lower().startswith(("http://", "https://", "mailto:")):
            continue
        if not target or target == "#":
            findings.append(_link_finding(line, "empty link", "This added line has a Markdown link with no target."))
            continue
        if not target.startswith("#") or not document:
            continue
        anchor = target[1:].split()[0].lower()
        if anchor not in slugs:
            findings.append(
                _link_finding(line, f"#{anchor}", f"This added line links to #{anchor}, which is not a heading in the file.")
            )
    return findings


def _link_finding(line: AddedLine, label: str, description: str) -> Finding:
    return Finding(
        severity="medium",
        category="documentation",
        file=line.path,
        line=line.line,
        title="Broken documentation link",
        description=description,
        evidence=f"Added line {line.line}: {line.text.strip()}",
        confidence=0.8,
        suggested_fix=f"Point the link at a real heading, or remove the {label} target.",
    )


def _required_terms(text: str) -> set[str]:
    if not _REQUIRE.search(text):
        return set()
    return _terms(text) - _denied_terms(text)


def _denied_terms(text: str) -> set[str]:
    return {term for term in _terms(text) if _denies(text, term)}


def _requires_term(text: str, term: str) -> bool:
    return bool(_REQUIRE.search(text) and re.search(rf"\b{re.escape(term)}\b", text, re.IGNORECASE) and not _denies(text, term))


def _denies(text: str, term: str) -> bool:
    pattern = rf"\b(no|without)\s+{re.escape(term)}\b|\bnot\b.{{0,40}}\b{re.escape(term)}\b"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _terms(text: str) -> set[str]:
    return {word.lower() for word in _WORD.findall(text) if word.lower() not in _STOP}


def _other_lines(document: str, added: str) -> list[str]:
    skipped = False
    others: list[str] = []
    for raw in document.splitlines():
        if not skipped and raw.strip() == added.strip():
            skipped = True
            continue
        others.append(raw)
    return others


def _heading_slugs(document: str) -> set[str]:
    slugs = set()
    for match in _HEADING.finditer(document):
        title = re.sub(r"[^\w\s-]", "", match.group("title").lower())
        slug = re.sub(r"\s+", "-", title).strip("-")
        if slug:
            slugs.add(slug)
    return slugs


def _first_added_line(patch: str, path: str) -> int:
    for line in added_lines(patch):
        if line.path == path:
            return line.line
    return 1
