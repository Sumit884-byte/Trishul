from __future__ import annotations

from pathlib import Path
from uuid import uuid4
import shutil
import subprocess

from .compare import compare_findings
from .config import Settings, resolve_repository
from .orchestrator import ReviewOrchestrator
from .schemas import FixSession, Finding, VerificationResult
from .sessions import SessionStore, _now
from .verifier import ProjectVerifier
from .workspace import FixWorkspace


class FixWorkflow:
    def __init__(self, store: SessionStore | None = None, orchestrator: ReviewOrchestrator | None = None):
        self.store = store or SessionStore()
        self.orchestrator = orchestrator or ReviewOrchestrator()

    def create(self, repository: Path, finding: Finding, review_id: str = "local-review") -> FixSession:
        if not finding.suggestion:
            raise ValueError("This finding has no generated safe suggestion")
        session_id = uuid4().hex
        workspace = FixWorkspace(repository, session_id)
        patch = workspace.apply_line(finding.file, finding.line, finding.suggestion)
        session = FixSession(
            session_id=session_id,
            review_id=review_id,
            finding_id=uuid4().hex,
            repository_path=str(repository),
            source_revision=_revision(repository),
            workspace_path=str(workspace.path),
            finding=finding,
            patch=patch,
            status="previewed",
            before_findings=[finding],
            created_at=_now(),
            updated_at=_now(),
        )
        return self.store.save(session)

    def get(self, session_id: str) -> FixSession:
        session = self.store.get(session_id)
        if not session:
            raise ValueError("Fix session not found")
        return session

    def approve(self, session_id: str) -> FixSession:
        session = self.get(session_id)
        if session.status != "previewed":
            raise ValueError(f"Cannot approve session in state '{session.status}'")
        session.status = "approved"
        return self.store.save(session)

    def verify(self, session_id: str) -> FixSession:
        session = self.get(session_id)
        if session.status != "approved":
            raise ValueError("Approve the fix before verification")
        session.status = "verifying"
        self.store.save(session)
        workspace = FixWorkspace.__new__(FixWorkspace)
        workspace.path = Path(session.workspace_path)
        before = ProjectVerifier(workspace.path, focus_file=session.finding.file).run()
        workspace.reset_to_baseline()
        try:
            workspace.apply_line(session.finding.file, session.finding.line, session.finding.suggestion or "")
        except (OSError, ValueError) as exc:
            session.verification = VerificationResult(status="failed", failed=[str(exc)])
            session.status = "verification_failed"
            return self.store.save(session)
        after = ProjectVerifier(workspace.path, focus_file=session.finding.file).run()
        result = VerificationResult(
            status="failed" if after.status == "failed" else "passed" if after.status == "passed" else "not_run",
            commands_run=after.commands_run,
            passed=after.passed,
            failed=after.failed,
            skipped=after.skipped,
            duration=before.duration + after.duration,
            before=before,
            after=after,
        )
        session.verification = result
        session.status = "verified" if result.status == "passed" else "verification_failed"
        return self.store.save(session)

    async def rereview(self, session_id: str) -> FixSession:
        session = self.get(session_id)
        if session.status != "verified":
            raise ValueError("A verified session is required before re-review")
        response = await self.orchestrator.review(session.workspace_path, "working")
        session.after_findings = response.findings
        session.comparison = compare_findings(session.before_findings, session.after_findings)
        session.status = "ready_to_apply" if all(item.status == "resolved" for item in session.comparison if item.finding.title == session.finding.title) else "re_reviewed"
        return self.store.save(session)

    def apply(self, session_id: str, settings: Settings) -> FixSession:
        session = self.get(session_id)
        if session.status != "ready_to_apply":
            raise ValueError("Only a successfully re-reviewed session can be applied")
        source = resolve_repository(session.repository_path, settings)
        workspace = Path(session.workspace_path).resolve()
        target = (source / session.finding.file).resolve()
        source_file = (workspace / session.finding.file).resolve()
        if source not in target.parents or workspace not in source_file.parents:
            raise ValueError("Unsafe apply path")
        shutil.copy2(source_file, target)
        session.status = "applied_to_worktree"
        return self.store.save(session)

    def discard(self, session_id: str) -> FixSession:
        session = self.get(session_id)
        if session.workspace_path:
            shutil.rmtree(Path(session.workspace_path).parent, ignore_errors=True)
        session.status = "discarded"
        return self.store.save(session)


def _revision(repository: Path) -> str | None:
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repository, capture_output=True, text=True)
    return result.stdout.strip() or None if result.returncode == 0 else None
