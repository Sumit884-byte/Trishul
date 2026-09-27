import re

from .diff import added_lines
from .schemas import ChangeSummary, Finding, PeerArgument

PEER_AGENT = "Peer review"
_MAX_ADOPTED = 10

_KNOWN_TOOLS = (
    ("coderabbit", "CodeRabbit"),
    ("copilot", "Copilot"),
    ("sonar", "Sonar"),
    ("semgrep", "Semgrep"),
    ("snyk", "Snyk"),
    ("codeql", "CodeQL"),
    ("greptile", "Greptile"),
    ("sourcery", "Sourcery"),
    ("deepsource", "DeepSource"),
    ("bugbot", "Bugbot"),
    ("ellipsis", "Ellipsis"),
    ("cubic", "Cubic"),
)
_SKIPPED_BOTS = ("trishul", "dependabot", "renovate", "github-actions")
_CLAIMS = (
    ("security", ("injection", "secret", "credential", "xss", "eval", "sql", "shell", "vulnerab", "hardcoded", "pickle")),
    ("bug", ("bug", "exception", "crash", "incorrect", "wrong", "instead", "whereas", "rather than", "should", "does not", "doesn't", "without ", "defer", "swallow", "bare except", "leak", "error handling")),
    ("test", ("coverage", "untested", "missing test", "no test", "without a test")),
    ("performance", ("performance", "slow", "n+1", "blocking", "inside a loop")),
    ("maintainability", ("maintainability", "readability", "complexity", "refactor")),
)
_CLEANUP = re.compile(r"remove this|delete the redundant|redundant (?:comment|test-heading|assertion|registration|narration)", re.IGNORECASE)
_LINE_HINT = re.compile(r"\blines?\s+(\d+)", re.IGNORECASE)
_SUGGESTION = re.compile(r"```suggestion\n(?P<body>.*?)```", re.DOTALL)


def tool_name(author: str) -> str | None:
    text = author.strip().lower()
    if not text or any(skip in text for skip in _SKIPPED_BOTS):
        return None
    for key, name in _KNOWN_TOOLS:
        if key in text:
            return name
    if text.endswith("[bot]"):
        return author.split("[", 1)[0].strip() or None
    return None


def consider_peers(
    comments: list[dict],
    change: ChangeSummary,
    findings: list[Finding],
) -> tuple[list[PeerArgument], list[Finding]]:
    added = {(line.path, line.line): line.text for line in added_lines(change.patch)}
    covered = {(item.file, item.line): item.agent for item in findings}
    arguments: list[PeerArgument] = []
    adopted: list[Finding] = []
    for comment in comments:
        author = str(comment.get("author") or "")
        tool = tool_name(author)
        if tool is None:
            continue
        body = str(comment.get("body") or "").strip()
        path = comment.get("path")
        file = path if isinstance(path, str) and path else None
        number = _resolve_line(file, comment.get("line"), body, comment.get("diff_hunk"), added)
        stance, reason, finding = _argue(tool, body, file, number, added, covered)
        arguments.append(PeerArgument(tool=tool, stance=stance, file=file, line=number, reason=reason, adopted=finding is not None))
        if finding is not None and len(adopted) < _MAX_ADOPTED:
            adopted.append(finding)
            covered[(finding.file, finding.line)] = finding.agent
    return arguments, adopted


def _argue(
    tool: str,
    body: str,
    file: str | None,
    line: int | None,
    added: dict[tuple[str, int], str],
    covered: dict[tuple[str, int], str],
) -> tuple[str, str, Finding | None]:
    if not file or line is None:
        return "disagree", f"{tool} did not cite an added line, so the comment stays out of the findings.", None
    if _CLEANUP.search(body):
        return "disagree", f"{tool}'s note on {file}:{line} only asks to delete a comment.", None
    source = added.get((file, line))
    if source is None:
        return "disagree", f"{tool} commented on {file}:{line}, which is not a line added in this diff.", None
    existing = covered.get((file, line))
    if existing:
        return "agree", f"{tool} points at {file}:{line}, which {existing} already reported.", None
    category = _category(body)
    suggestion = _suggestion(body)
    if category is None and suggestion is None:
        return "disagree", f"{tool}'s note on {file}:{line} does not state a bug, security, test, performance, or maintainability claim.", None
    claim = category or "maintainability"
    severity = "high" if claim == "security" else "medium"
    title = _title(body)
    description = f"Agreed with {tool}: the comment cites added line {file}:{line} and states a {claim} claim."
    fix = suggestion if suggestion else f"Confirm {tool}'s recommendation before changing the line."
    finding = Finding(
        severity=severity,
        category=claim,
        file=file,
        line=line,
        title=title,
        description=description,
        evidence=source.strip() or body[:180],
        confidence=0.6,
        suggested_fix=fix,
        suggestion=suggestion,
        agent=PEER_AGENT,
    )
    return "agree", f"Adopted {tool}'s {claim} claim on {file}:{line} because it cites an added line.", finding


def _resolve_line(file: str | None, line, body: str, hunk, added: dict[tuple[str, int], str]) -> int | None:
    if file and isinstance(line, int) and line >= 1 and (file, line) in added:
        return line
    if file:
        for match in _LINE_HINT.finditer(body):
            number = int(match.group(1))
            if (file, number) in added:
                return number
    recovered = _line_from_hunk(hunk) if isinstance(hunk, str) else None
    if file and recovered is not None and (file, recovered) in added:
        return recovered
    return line if isinstance(line, int) and line >= 1 else None


def _line_from_hunk(hunk: str) -> int | None:
    match = re.search(r"@@ -\d+(?:,\d+)? \+(\d+)", hunk)
    if not match:
        return None
    new_line = int(match.group(1))
    last = None
    for raw in hunk.splitlines():
        if raw.startswith("@@"):
            continue
        prefix = raw[:1]
        if prefix == "+":
            last = new_line
            new_line += 1
        elif prefix == "-":
            continue
        elif prefix == "\\":
            continue
        else:
            new_line += 1
    return last


def _category(body: str) -> str | None:
    text = body.lower()
    for category, words in _CLAIMS:
        if any(word in text for word in words):
            return category
    return None


def _suggestion(body: str) -> str | None:
    match = _SUGGESTION.search(body)
    if not match:
        return None
    text = match.group("body").strip("\n")
    if not text or "\n" in text:
        return None
    return text


def _title(body: str) -> str:
    line = body.splitlines()[0].strip() if body else "Outside review comment"
    line = re.sub(r"^[#>*\-\s]+", "", line)
    line = line.replace("**", "").strip()
    if not line:
        line = "Outside review comment"
    return line[:80]
