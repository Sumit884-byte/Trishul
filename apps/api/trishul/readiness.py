from .schemas import Finding, VerificationSummary


def calculate_readiness(findings: list[Finding], verification: VerificationSummary | None, errors: list[str], block_merge_on: tuple[str, ...] = ()) -> tuple[int, str, list[str]]:
    score = 100
    reasons: list[str] = []
    for finding in findings:
        penalty = {"high": 35, "medium": 15, "low": 5}[finding.severity]
        score -= penalty
        reasons.append(f"{finding.severity.title()} {finding.category} finding: -{penalty}")
    if any(item.category == "test" for item in findings):
        score -= 10
        reasons.append("Changed source has a test coverage concern: -10")
    if verification and verification.dropped:
        score -= min(10, verification.dropped * 2)
        reasons.append(f"{verification.dropped} unverified finding(s) removed: confidence reduced")
    if errors:
        score -= min(15, len(errors) * 5)
        reasons.append(f"{len(errors)} review execution error(s): confidence reduced")
    score = max(0, min(100, score))
    policy_blockers = [item for item in findings if item.category in block_merge_on]
    if policy_blockers:
        reasons.append("Repository policy blocks merge on: " + ", ".join(sorted({item.category for item in policy_blockers})))
    status = "BLOCKED" if any(item.severity == "high" for item in findings) or policy_blockers else "READY TO MERGE" if score >= 85 and not errors else "NEEDS ATTENTION"
    if not findings:
        reasons.insert(0, "No actionable findings remain")
    return score, status, reasons
