from .schemas import Finding, FindingComparison
import re


def compare_findings(before: list[Finding], after: list[Finding]) -> list[FindingComparison]:
    result: list[FindingComparison] = []
    used: set[int] = set()
    for finding in before:
        match = next((i for i, candidate in enumerate(after) if i not in used and _similar(finding, candidate)), None)
        if match is None:
            result.append(FindingComparison(finding=finding, status="resolved", evidence="Original finding was not reproduced after the isolated fix."))
        else:
            used.add(match)
            candidate = after[match]
            status = "still_present" if candidate.title == finding.title else "changed"
            result.append(FindingComparison(finding=candidate, status=status, evidence="A matching finding remains after re-review."))
    for index, finding in enumerate(after):
        if index not in used:
            result.append(FindingComparison(finding=finding, status="new", evidence="Finding appeared only after the isolated fix."))
    return result


def _similar(left: Finding, right: Finding) -> bool:
    title = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    return left.category == right.category and left.file == right.file and (title(left.title) == title(right.title) or abs(left.line - right.line) <= 2)
