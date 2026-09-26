import subprocess
from pathlib import Path

from apps.api.trishul.schemas import Finding
from apps.api.trishul.sessions import SessionStore
from apps.api.trishul.workflow import FixWorkflow


def _repo(path: Path) -> Path:
    path.mkdir()
    (path / "app.py").write_text("try:\n    work()\nexcept:\n    pass\n", encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=path, check=True)
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--quiet", "-m", "base"], cwd=path, check=True)
    return path


def _finding() -> Finding:
    return Finding(
        severity="high", category="bug", file="app.py", line=3,
        title="Bare except", description="d", evidence="Added line 3: except:",
        confidence=0.9, suggested_fix="Catch a specific exception.",
        suggestion="except Exception as error:",
    )


def test_session_persists_preview_and_requires_approval(tmp_path: Path):
    repo = _repo(tmp_path / "repo")
    workflow = FixWorkflow(SessionStore(tmp_path / "sessions.db"))
    session = workflow.create(repo, _finding())
    assert workflow.get(session.session_id).status == "previewed"
    try:
        workflow.verify(session.session_id)
    except ValueError as error:
        assert "Approve" in str(error)
    else:
        raise AssertionError("verification should require approval")
    assert workflow.approve(session.session_id).status == "approved"


def test_verification_records_before_and_after_results(tmp_path: Path):
    repo = _repo(tmp_path / "repo")
    workflow = FixWorkflow(SessionStore(tmp_path / "sessions.db"))
    session = workflow.create(repo, _finding())
    workflow.approve(session.session_id)
    result = workflow.verify(session.session_id)
    assert result.verification is not None
    assert result.verification.before is not None
    assert result.verification.after is not None
