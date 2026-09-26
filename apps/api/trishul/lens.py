"""IBM Bob review lens.

Follows `.bob/skills/review-lens/SKILL.md`: read the diff and the current
file text, then describe what changes for users and which tests are missing.
"""

from pathlib import Path
import re

from .agents import _heading_slugs
from .github import GitHubError, PullRequestSnapshot
from .schemas import ChangeSummary, ReviewBrief, ReviewLens


_CODE = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".java", ".php", ".rs"}
_DOCS = {".md", ".mdx", ".rst"}
_STOP = {
    "about", "after", "again", "being", "could", "every", "other", "should",
    "their", "there", "these", "those", "which", "would",
}
_LINK = re.compile(r"\[[^\]]*\]\((#[^)\s]+)\)")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_-]{4,}")
_SYMBOL = re.compile(r"^\s*(?:export\s+default\s+function|export\s+function|async\s+function|function|async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)")


def read_lens(
    repository: Path,
    change: ChangeSummary,
    snapshot: PullRequestSnapshot | None,
    github,
    brief: ReviewBrief | None = None,
) -> ReviewLens:
    added, removed = _diff_lines(change.patch)
    bodies = _bodies(repository, change, snapshot, github)
    related = _related_tests(repository, change)
    return ReviewLens(
        user_change=_user_change(change, added, removed, bodies),
        signals=_signals(added, change),
        questions=_questions(change, added, removed, bodies),
        test_gaps=_test_gaps(change, added, bodies, related, brief),
        related_tests=related,
    )


def _user_change(change: ChangeSummary, added: list[tuple[str, str]], removed: list[tuple[str, str]], bodies: dict[str, str]) -> str:
    if not change.files:
        return "The diff has no reviewed files."
    path = change.files[0].path
    added_text = _quote(added)
    removed_text = _quote(removed)
    if _docs_only(change):
        parts = [f"Readers of `{path}` see a documentation edit."]
        if removed_text:
            parts.append(f"The previous wording said: {removed_text}")
        if added_text:
            parts.append(f"The new wording says: {added_text}")
        leftover = _leftover(bodies.get(path, ""), removed, added)
        if leftover:
            parts.append(f"The same file still says: {leftover}")
        return " ".join(parts)
    names = _symbols(added)
    detail = f" It adds {', '.join(names[:4])}." if names else ""
    count = len(change.files)
    word = "file" if count == 1 else "files"
    return f"This change edits {count} {word} (+{change.additions}/-{change.deletions}).{detail}"


def _signals(added: list[tuple[str, str]], change: ChangeSummary) -> list[str]:
    text = " ".join(line for _, line in added).lower()
    signals = []
    checks = (
        ("rdma", "RDMA or network transport"),
        ("nvlink", "NVLink or GPU transport"),
        ("kubernetes", "Kubernetes deployment"),
        ("auth", "Authentication or authorization"),
        ("token", "Authentication or authorization"),
        ("database", "Data or persistence behavior"),
        ("migration", "Data or persistence behavior"),
        ("endpoint", "API or user-facing behavior"),
        ("route", "API or user-facing behavior"),
    )
    for needle, label in checks:
        if needle in text and label not in signals:
            signals.append(label)
    if _docs_only(change) and "Documentation" not in signals:
        signals.insert(0, "Documentation")
    if not signals:
        signals.append("Internal implementation behavior")
    return signals[:4]


def _questions(change: ChangeSummary, added: list[tuple[str, str]], removed: list[tuple[str, str]], bodies: dict[str, str]) -> list[str]:
    questions = []
    path = change.files[0].path if change.files else ""
    if _leftover(bodies.get(path, ""), removed, added):
        questions.append("Does an unchanged section still describe the behavior this diff removed?")
    missing = _missing_anchors(added, bodies)
    if missing:
        anchor, _line = missing[0]
        questions.append(f"Where should {anchor} point, now that the heading is not in the file?")
    if not _docs_only(change) and not any(_is_test(item.path) for item in change.files):
        questions.append("What existing behavior proves this change is safe?")
    if not questions:
        questions.append("Does the new wording match the behavior the rest of the file describes?")
    return questions[:3]


def _test_gaps(
    change: ChangeSummary,
    added: list[tuple[str, str]],
    bodies: dict[str, str],
    related: list[str],
    brief: ReviewBrief | None,
) -> list[str]:
    if not change.files:
        return []
    if _docs_only(change):
        gaps = ["No application test covers this diff because it does not change executable source."]
        missing = _missing_anchors(added, bodies)
        for anchor, path in missing[:2]:
            gaps.append(f"Retarget or add the heading for {anchor}, linked from an added line in {path}.")
        checks = _doc_checks(brief)
        if checks:
            gaps.append("Documentation checks already read for this commit: " + "; ".join(checks) + ".")
        return gaps[:4]
    if related:
        return [f"Existing tests mention this code: {', '.join(related[:3])}."]
    names = _symbols(added)
    target = names[0] if names else Path(change.files[0].path).name
    return [f"Add a regression test that fails if `{target}` loses the behavior in this diff."]


def _doc_checks(brief: ReviewBrief | None) -> list[str]:
    if brief is None:
        return []
    named = []
    for job in brief.ci.jobs:
        if job.status == "configured":
            continue
        if re.search(r"doc|link|lint|fern|lychee", job.name, re.IGNORECASE):
            named.append(f"{job.name} {job.status}")
    return named[:4]


def _bodies(repository: Path, change: ChangeSummary, snapshot: PullRequestSnapshot | None, github) -> dict[str, str]:
    bodies = dict(change.documents)
    root = repository.resolve()
    fetcher = getattr(github, "fetch_text", None)
    for item in change.files[:6]:
        if item.path in bodies:
            continue
        local = _read_local(root, item.path)
        if local is not None:
            bodies[item.path] = local
            continue
        if snapshot is not None and callable(fetcher):
            try:
                bodies[item.path] = fetcher(snapshot, item.path)
            except GitHubError:
                continue
    return bodies


def _read_local(root: Path, relative: str) -> str | None:
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    if path.stat().st_size > 200_000:
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _related_tests(repository: Path, change: ChangeSummary) -> list[str]:
    stems = [Path(item.path).stem for item in change.files if Path(item.path).suffix.lower() in _CODE and not _is_test(item.path)]
    if not stems or not any(_read_local(repository.resolve(), item.path) for item in change.files):
        return []
    root = repository.resolve()
    found: list[str] = []
    tests = root / "tests"
    if not tests.is_dir():
        return []
    for path in sorted(tests.rglob("*.py")):
        if not path.is_file() or path.stat().st_size > 200_000:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if any(stem in text for stem in stems):
            found.append(path.relative_to(root).as_posix())
        if len(found) >= 4:
            break
    return found


def _diff_lines(patch: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    added: list[tuple[str, str]] = []
    removed: list[tuple[str, str]] = []
    path = ""
    for raw in patch.splitlines():
        if raw.startswith("+++ b/"):
            path = raw[6:]
        elif raw.startswith("+") and not raw.startswith("+++"):
            added.append((path, raw[1:]))
        elif raw.startswith("-") and not raw.startswith("---"):
            removed.append((path, raw[1:]))
    return added, removed


def _quote(lines: list[tuple[str, str]]) -> str:
    kept = []
    for _, line in lines:
        text = line.strip()
        if not text or text.startswith(("|", "```", "<!--")) or set(text) <= {"-", "|", " "}:
            continue
        kept.append(text)
        if sum(len(item) for item in kept) > 280:
            break
    quote = " ".join(kept)[:280].strip()
    return f"“{quote}”" if quote else ""


def _leftover(body: str, removed: list[tuple[str, str]], added: list[tuple[str, str]]) -> str:
    if not body or not removed:
        return ""
    added_blob = " ".join(line for _, line in added).lower()
    terms: list[str] = []
    for _, line in removed:
        for word in _WORD.findall(line):
            if word.lower() in _STOP or word.lower() in added_blob or word in terms:
                continue
            terms.append(word)
    added_lines = {line.strip() for _, line in added}
    for raw in body.splitlines():
        text = raw.strip()
        if not text or text in added_lines:
            continue
        for term in terms:
            if term in text:
                return text[:180]
    return ""


def _missing_anchors(added: list[tuple[str, str]], bodies: dict[str, str]) -> list[tuple[str, str]]:
    missing = []
    seen: set[str] = set()
    for path, line in added:
        slugs = _heading_slugs(bodies.get(path, ""))
        for match in _LINK.finditer(line):
            anchor = match.group(1)
            slug = anchor[1:]
            if slug and slug not in slugs and anchor not in seen:
                seen.add(anchor)
                missing.append((anchor, path))
    return missing


def _symbols(added: list[tuple[str, str]]) -> list[str]:
    names = []
    for _, line in added:
        match = _SYMBOL.match(line)
        if match and match.group(1) not in names:
            names.append(match.group(1))
    return names


def _docs_only(change: ChangeSummary) -> bool:
    suffixes = {Path(item.path).suffix.lower() for item in change.files}
    return bool(suffixes) and suffixes <= _DOCS


def _is_test(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") or name.endswith(("_test.py", ".test.js", ".spec.ts", ".spec.js")) or "/tests/" in f"/{path}" or path.startswith("tests/")
