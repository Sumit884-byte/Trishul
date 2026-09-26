from pathlib import Path
import re

from .diff import added_lines
from .schemas import ChangeSummary, CheckItem, Finding, Walkthrough, WalkthroughFile


_SYMBOL = re.compile(r"^\s*(?:export\s+default\s+function|export\s+function|async\s+function|function|async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)")


def build_walkthrough(change: ChangeSummary, findings: list[Finding], ignored: list[str], profile: str) -> Walkthrough:
    files = [_file_note(change, item.path, item.status, item.additions, item.deletions) for item in change.files]
    high = sum(1 for finding in findings if finding.severity == "high")
    effort = _effort(change.additions + change.deletions, high)
    summary = _summary(change, files, effort)
    checks = [
        CheckItem(label="No high-severity findings", passed=high == 0),
        CheckItem(label="Tests accompany changed source", passed=not any(finding.category == "test" for finding in findings)),
        CheckItem(label="Generated and lock files skipped", passed=True),
    ]
    return Walkthrough(
        effort=effort,
        summary=summary,
        files=files,
        diagram=_diagram(files),
        checks=checks,
        ignored=ignored,
        profile=profile,
    )


def walkthrough_markdown(walkthrough: Walkthrough, findings: list[Finding], brief=None) -> str:
    rows = "\n".join(
        f"| `{item.path}` | {item.status} | +{item.additions} / -{item.deletions} | {item.notes} |"
        for item in walkthrough.files
    ) or "| — | — | — | No reviewed files |"
    checks = "\n".join(f"- [{'x' if item.passed else ' '}] {item.label}" for item in walkthrough.checks)
    ignored = ", ".join(f"`{path}`" for path in walkthrough.ignored) or "none"
    nits = [finding for finding in findings if finding.nit]
    nit_block = ""
    if nits:
        items = "\n\n".join(
            f"**{finding.file}:{finding.line} {finding.title}.** {finding.description}"
            for finding in nits
        )
        nit_block = f"\n\n<details>\n<summary>Nitpicks ({len(nits)})</summary>\n\n{items}\n\n</details>"
    diagram = f"\n\n```mermaid\n{walkthrough.diagram}\n```" if walkthrough.diagram else ""
    review = ""
    if brief is not None:
        from .ci import brief_markdown

        review = brief_markdown(brief, findings) + "\n\n"
    return (
        f"{review}## Walkthrough\n\n{walkthrough.summary}\n\n"
        f"**Profile:** {walkthrough.profile} · **Estimated effort:** {walkthrough.effort}\n\n"
        f"| File | Status | Lines | Notes |\n| --- | --- | --- | --- |\n{rows}"
        f"{diagram}\n\n### Pre-merge checks\n\n{checks}\n\nIgnored: {ignored}.{nit_block}"
    )


def _file_note(change: ChangeSummary, path: str, status: str, additions: int, deletions: int) -> WalkthroughFile:
    names = []
    for line in added_lines(change.patch):
        if line.path != path:
            continue
        match = _SYMBOL.match(line.text)
        if match and match.group(1) not in names:
            names.append(match.group(1))
    if names:
        notes = "Adds " + ", ".join(names[:6])
    elif additions or deletions:
        notes = "Edits existing lines"
    else:
        notes = "No line changes"
    return WalkthroughFile(path=path, status=status, additions=additions, deletions=deletions, notes=notes)


def _summary(change: ChangeSummary, files: list[WalkthroughFile], effort: str) -> str:
    count = len(files)
    file_word = "file" if count == 1 else "files"
    if count == 0:
        return "No reviewed source changes. Lockfiles, generated files, and ignored paths were skipped."
    highlighted = [item.notes for item in files if item.notes.startswith("Adds ")]
    detail = f" {highlighted[0]}." if highlighted else ""
    return (
        f"This change touches {count} {file_word} (+{change.additions}/-{change.deletions}). "
        f"Estimated review effort is {effort}.{detail}"
    )


def _effort(lines: int, high: int) -> str:
    if lines > 800 or high >= 3:
        return "large"
    if lines > 250 or high >= 1:
        return "medium"
    if lines > 40:
        return "small"
    return "trivial"


def _diagram(files: list[WalkthroughFile]) -> str:
    shown = files[:8]
    if not shown:
        return ""
    nodes = []
    for index, item in enumerate(shown):
        label = f"{Path(item.path).name} +{item.additions}/-{item.deletions}"
        nodes.append(f"  f{index}[\"{label}\"]")
    links = [f"  f{index} --> f{index + 1}" for index in range(len(shown) - 1)]
    return "flowchart LR\n" + "\n".join(nodes + links)
