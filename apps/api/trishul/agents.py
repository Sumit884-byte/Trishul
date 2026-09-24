from abc import ABC, abstractmethod

from .schemas import ChangeSummary, Finding, RepositorySummary


class ReviewAgent(ABC):
    name: str

    @abstractmethod
    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        raise NotImplementedError


class MockBugAgent(ReviewAgent):
    name = "Bug Agent"

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        findings = []
        for changed in change.files:
            if changed.additions > 0 and changed.path.endswith((".py", ".js", ".ts", ".tsx")):
                findings.append(Finding(severity="medium", category="bug", file=changed.path, line=1, title="Review changed control flow", description="This changed source file contains new executable code that should be checked for edge cases and error handling.", evidence=f"Git diff adds {changed.additions} line(s) to {changed.path}.", confidence=0.62, suggested_fix="Add or update a focused regression test for the changed behavior."))
        return findings
