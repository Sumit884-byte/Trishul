from .diff import added_lines, removed_lines
from .schemas import ChangeSummary, Finding, VerificationSummary


def verify_findings(findings: list[Finding], change: ChangeSummary) -> tuple[list[Finding], VerificationSummary]:
    cited = {(line.path, line.line) for line in added_lines(change.patch)}
    cited.update(removed_lines(change.patch))
    kept: list[Finding] = []
    dropped = 0
    for finding in findings:
        if (finding.file, finding.line) in cited:
            kept.append(finding)
        else:
            dropped += 1
    return kept, VerificationSummary(checked=len(findings), kept=len(kept), dropped=dropped)
