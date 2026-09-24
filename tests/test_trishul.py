import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.api.trishul.agents import BugAgent, SecurityAgent
from apps.api.trishul.diff import DiffError, DiffParser, added_lines
from apps.api.trishul.main import app
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.providers import OpenAIReviewAgent
from apps.api.trishul.schemas import ChangeSummary, RepositorySummary
from apps.api.trishul.config import Settings
from tests.conftest import git, init_repo

client = TestClient(app)


def _patch(path: str, body: str) -> str:
    lines = body.splitlines()
    hunk = "\n".join(f"+{line}" for line in lines)
    return f"diff --git a/{path} b/{path}\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{hunk}\n"


def test_diff_parser_counts_added_lines_and_status(tmp_path):
    init_repo(tmp_path)
    (tmp_path / "x.py").write_text("print('x')\n")
    git(tmp_path, "add", "x.py")
    result = DiffParser().parse(str(tmp_path), "staged")
    assert result.files[0].path == "x.py"
    assert result.files[0].status == "added"
    assert result.additions == 1


def test_diff_parser_keeps_paths_with_spaces(tmp_path):
    init_repo(tmp_path)
    (tmp_path / "foo bar.py").write_text("value = 1\n")
    git(tmp_path, "add", "foo bar.py")
    result = DiffParser().parse(str(tmp_path), "staged")
    assert result.files[0].path == "foo bar.py"
    assert added_lines(result.patch)[0].text == "value = 1"


def test_diff_parser_reports_renames(tmp_path):
    init_repo(tmp_path)
    (tmp_path / "old.py").write_text("value = 1\n")
    git(tmp_path, "add", "old.py")
    git(tmp_path, "commit", "-m", "init")
    git(tmp_path, "mv", "old.py", "new.py")
    result = DiffParser().parse(str(tmp_path), "staged")
    assert result.files[0].status == "renamed"
    assert result.files[0].path == "new.py"
    assert result.files[0].previous_path == "old.py"


def test_diff_parser_includes_untracked_files(tmp_path):
    init_repo(tmp_path)
    git(tmp_path, "commit", "--allow-empty", "-m", "init")
    (tmp_path / "fresh.py").write_text("value = 1\n")
    result = DiffParser().parse(str(tmp_path), "working")
    assert result.files[0].path == "fresh.py"
    assert result.files[0].status == "added"
    assert result.additions == 1


def test_analyzer_includes_untracked_files(tmp_path):
    from apps.api.trishul.repository import RepositoryAnalyzer

    repo = init_repo(tmp_path)
    git(repo, "commit", "--allow-empty", "-m", "init")
    (repo / "fresh.py").write_text("value = 1\n")
    summary = RepositoryAnalyzer().analyze(str(repo))
    assert "fresh.py" in summary.files
    assert summary.file_count == 1


def test_diff_parser_surfaces_git_errors(tmp_path):
    with pytest.raises(DiffError):
        DiffParser().parse(str(tmp_path), "working")


def test_diff_parser_rejects_option_like_ranges(tmp_path):
    init_repo(tmp_path)
    with pytest.raises(DiffError, match="Invalid commit range"):
        DiffParser().parse(str(tmp_path), "committed", "--output=/tmp/trishul")


def test_quoted_patch_header_preserves_spaces():
    patch = 'diff --git "a/foo bar.py" "b/foo bar.py"\n--- "a/foo bar.py"\n+++ "b/foo bar.py"\n@@ -0,0 +1 @@\n+value = 1\n'
    assert added_lines(patch)[0].path == "foo bar.py"


def test_bug_agent_uses_the_added_line_and_ignores_clean_code():
    repo = RepositorySummary(name="demo", branch="main")
    clean = ChangeSummary(source="working", patch=_patch("app.py", "def add(left, right):\n    return left + right"))
    assert asyncio.run(BugAgent().review(repo, clean)) == []
    buggy = ChangeSummary(source="working", patch=_patch("app.py", "def run():\n    try:\n        work()\n    except:\n        pass"))
    findings = asyncio.run(BugAgent().review(repo, buggy))
    assert findings[0].title == "Bare except swallows all errors"
    assert findings[0].line == 4
    assert findings[0].confidence <= 1


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_review_endpoint_reports_real_findings(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    (repo / "app.py").write_text("def run():\n    try:\n        work()\n    except:\n        pass\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("CODELENS_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("CODELENS_LLM_PROVIDER", "mock")
    response = client.post("/api/reviews", json={"repository_path": str(repo), "diff_source": "staged"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert "patch" not in body["change"]
    bare = next(item for item in body["findings"] if item["title"] == "Bare except swallows all errors")
    assert bare["line"] == 4
    assert bare["file"] == "app.py"
    assert body["verification"]["dropped"] == 0
    assert any(item["category"] == "test" for item in body["findings"])
    assert "Bug Agent" in body["agents"]
    assert "Verification" not in body["agents"]


def test_review_endpoint_rejects_paths_outside_the_allowed_root(monkeypatch):
    monkeypatch.setenv("CODELENS_ALLOWED_ROOT", str(Path.cwd()))
    response = client.post("/api/reviews", json={"repository_path": "/etc"})
    assert response.status_code == 400
    assert response.json()["detail"] == "Repository path is outside the allowed root"


def test_review_endpoint_returns_git_failure(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("CODELENS_ALLOWED_ROOT", str(tmp_path))
    response = client.post("/api/reviews", json={"repository_path": str(empty), "diff_source": "working"})
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "failed"
    assert body["findings"] == []
    assert body["errors"]


def test_review_requires_token_when_configured(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    git(repo, "commit", "--allow-empty", "-m", "init")
    monkeypatch.setenv("CODELENS_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("CODELENS_API_TOKEN", "secret")
    payload = {"repository_path": str(repo), "diff_source": "working"}
    assert client.post("/api/reviews", json=payload).status_code == 401
    allowed = client.post("/api/reviews", json=payload, headers={"Authorization": "Bearer secret"})
    assert allowed.status_code == 200


def test_file_list_is_capped(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    for index in range(3):
        (repo / f"file{index}.py").write_text("value = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "init")
    monkeypatch.setenv("CODELENS_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("CODELENS_MAX_CONTEXT_FILES", "1")
    response = client.post("/api/reviews", json={"repository_path": str(repo), "diff_source": "working"})
    body = response.json()
    assert body["repository"]["file_count"] == 3
    assert body["repository"]["files"] == ["file0.py"]
    assert body["repository"]["files_truncated"] is True


def test_partial_status_when_one_agent_fails(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    (repo / "app.py").write_text("def run():\n    try:\n        work()\n    except:\n        pass\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("CODELENS_ALLOWED_ROOT", str(tmp_path))

    class BadAgent(SecurityAgent):
        name = "Bad Agent"

        async def review(self, repository, change):
            raise RuntimeError("boom")

    orchestrator = ReviewOrchestrator([BugAgent(), BadAgent()])
    result = asyncio.run(orchestrator.review(str(repo), "staged"))
    assert result.status == "partial"
    assert any(item.title == "Bare except swallows all errors" for item in result.findings)
    assert any(error.startswith("Bad Agent:") for error in result.errors)


def test_openai_findings_are_verified_against_the_diff():
    repo = RepositorySummary(name="demo", branch="main")
    change = ChangeSummary(source="working", patch=_patch("app.py", "def add(left, right):\n    return left + right"))
    content = """[{"severity":"low","category":"maintainability","file":"app.py","line":1,"title":"Real","description":"d","evidence":"e","confidence":0.4,"suggested_fix":"s"},{"severity":"high","category":"bug","file":"missing.py","line":9,"title":"Invented","description":"d","evidence":"e","confidence":0.4,"suggested_fix":"s"}]"""

    class FakeClient:
        async def post(self, url, json=None, headers=None):
            self.url = url
            request = httpx.Request("POST", url)
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]}, request=request)

    settings = Settings(
        repository=Path("."),
        allowed_root=Path("."),
        max_context_files=12,
        llm_provider="openai",
        cors_origins=["http://127.0.0.1:8000"],
        api_token=None,
        openai_api_key="test-key",
        openai_base_url="https://example.invalid/v1",
        openai_model="test-model",
        github_repo=None,
    )
    findings = asyncio.run(OpenAIReviewAgent(settings, FakeClient()).review(repo, change))
    assert [item.title for item in findings] == ["Real", "Invented"]
    from apps.api.trishul.verify import verify_findings

    kept, summary = verify_findings(findings, change)
    assert [item.title for item in kept] == ["Real"]
    assert summary.dropped == 1
