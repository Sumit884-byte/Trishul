import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.api.trishul.agents import BugAgent, PerformanceAgent, SecurityAgent
from apps.api.trishul.orchestration import merge_findings
from apps.api.trishul.diff import DiffError, DiffParser, _MAX_UNTRACKED_BYTES, added_lines, change_from_patch, parse_unified, patch_from_files
from apps.api.trishul.github import GitHubClient
from apps.api.trishul.main import app
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.providers import OpenAIReviewAgent
from apps.api.trishul.schemas import ChangeSummary, Finding, RepositorySummary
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
    assert added_lines(result.patch)[0].path == "foo bar.py"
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


def test_hunk_keeps_lines_that_start_with_plus_or_minus_runs():
    patch = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,3 +1,3 @@\n"
        "--- comment\n"
        "+++count\n"
        "+after\n"
    )
    added, counts, _removed = parse_unified(patch)
    assert [(line.line, line.text) for line in added] == [(1, "++count"), (2, "after")]
    assert counts["app.py"] == [2, 1]


def test_rename_only_spaced_paths_keep_the_destination(tmp_path):
    init_repo(tmp_path)
    (tmp_path / "old name.py").write_text("value = 1\n")
    git(tmp_path, "add", "old name.py")
    git(tmp_path, "commit", "-m", "init")
    git(tmp_path, "mv", "old name.py", "new name.py")
    result = DiffParser().parse(str(tmp_path), "staged")
    assert [item.path for item in result.files] == ["new name.py"]
    assert result.files[0].previous_path == "old name.py"
    assert result.files[0].status == "renamed"


def test_rename_header_with_spaces_uses_the_new_path():
    patch = (
        "diff --git a/old name.py b/new name.py\n"
        "--- a/old name.py\n"
        "+++ b/new name.py\t\n"
        "@@ -1 +1 @@\n"
        "-value = 1\n"
        "+value = 2\n"
    )
    added, counts, _removed = parse_unified(patch)
    assert added[0].path == "new name.py"
    assert added[0].line == 1
    assert list(counts) == ["new name.py"]


def test_untracked_read_stops_at_the_byte_cap(tmp_path):
    init_repo(tmp_path)
    git(tmp_path, "commit", "--allow-empty", "-m", "init")
    line = b"x\n"
    (tmp_path / "big.py").write_bytes(line * ((_MAX_UNTRACKED_BYTES // len(line)) + 1000))
    result = DiffParser().parse(str(tmp_path), "working")
    assert result.additions == _MAX_UNTRACKED_BYTES // len(line)


def test_chill_profile_keeps_test_gaps_in_the_walkthrough(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / ".trishul.yml").write_text("profile: chill\n")
    (repo / "app.py").write_text("def load_users():\n    return []\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "mock")
    result = asyncio.run(ReviewOrchestrator().review(str(repo), "staged"))
    assert result.findings == []
    test_check = next(item for item in result.walkthrough.checks if "test" in item.label.lower())
    assert test_check.passed is False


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


def test_orchestrator_runs_only_the_specialists_that_apply(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / "app.py").write_text("def run():\n    try:\n        work()\n    except:\n        pass\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "mock")
    result = asyncio.run(ReviewOrchestrator().review(str(repo), "staged"))
    selected = [item.agent for item in result.orchestration.assignments if item.selected]
    skipped = [item.agent for item in result.orchestration.assignments if not item.selected]
    assert selected == ["Bug Agent", "Security Agent", "Test Agent"]
    assert skipped == ["Performance Agent", "Maintainability Agent", "Docs Agent"]
    assert result.agents == selected
    assert "in parallel" in result.orchestration.summary
    assert "Performance Agent" in result.orchestration.summary


def test_performance_agent_joins_when_a_loop_sleeps():
    patch = (
        "diff --git a/app.py b/app.py\n"
        "--- /dev/null\n"
        "+++ b/app.py\n"
        "@@ -0,0 +1,3 @@\n"
        "+for item in items:\n"
        "+    time.sleep(1)\n"
        "+    use(item)\n"
    )
    selected, _reason = PerformanceAgent().assign(change_from_patch(patch, "working"))
    assert selected is True


def test_duplicate_findings_from_specialists_are_folded():
    shared = dict(
        severity="high",
        category="bug",
        file="app.py",
        line=4,
        title="Bare except swallows all errors",
        description="Same issue",
        evidence="except:",
        confidence=0.4,
        suggested_fix="Catch a specific exception.",
    )
    folded, merged = merge_findings(
        [
            Finding(**shared, agent="Bug Agent"),
            Finding(**{**shared, "agent": "Security Agent", "confidence": 0.9}),
        ]
    )
    assert merged == 1
    assert folded[0].agent == "Bug Agent, Security Agent"
    assert folded[0].confidence == 0.9
    raised = merge_findings(
        [
            Finding(**{**shared, "agent": "Bug Agent", "severity": "medium"}),
            Finding(**{**shared, "agent": "Security Agent", "severity": "high", "category": "security", "confidence": 0.5}),
        ]
    )
    assert raised[0][0].severity == "high"
    assert raised[0][0].category == "security"
    assert raised[0][0].confidence == 0.5


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_review_endpoint_reports_real_findings(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    (repo / "app.py").write_text("def run():\n    try:\n        work()\n    except:\n        pass\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "mock")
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


def test_github_repository_url_reviews_the_source_tree(monkeypatch):
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(Path.cwd()))
    source = "def run():\n    try:\n        work()\n    except:\n        pass\n"

    class GitHub(GitHubClient):
        def load_codebase(self, slug):
            change = change_from_patch(patch_from_files([("app.py", source)]), f"{slug}@main")
            summary = RepositorySummary(name="app", branch="main", commit="abc1234", files=["app.py"], file_count=1)
            return change, summary, "abc1234"

        def ci_sources(self, snapshot):
            return {}

        def commit_checks(self, snapshot):
            return []

    result = asyncio.run(ReviewOrchestrator(github=GitHub()).review("https://github.com/acme/app", "working"))
    assert result.repository.name == "app"
    assert result.change.source == "acme/app@main"
    assert result.github is None
    assert any("except" in item.title.lower() for item in result.findings)


def test_prepare_fix_reads_a_github_repository_file(tmp_path, monkeypatch):
    root = tmp_path / "remote"
    target = root / "app.py"
    target.parent.mkdir()
    target.write_text("try:\n    work()\nexcept:\n    pass\n")

    def materialize(self, slug, relative):
        assert slug == "acme/app"
        assert relative == "app.py"
        return root

    monkeypatch.setattr(GitHubClient, "materialize_file", materialize)
    response = client.post(
        "/api/fix-sessions",
        json={
            "repository_path": "https://github.com/acme/app",
            "finding": {
                "severity": "high",
                "category": "bug",
                "file": "app.py",
                "line": 3,
                "title": "Bare except",
                "description": "A bare except hides failures.",
                "evidence": "except:",
                "confidence": 0.9,
                "suggestion": "except Exception:",
            },
        },
    )
    assert response.status_code == 200
    assert "except Exception:" in response.json()["patch"]


def test_github_repository_and_pull_request_stay_separate():
    from apps.api.trishul.config import route_review_source

    path, pull, codebase = route_review_source("https://github.com/ai-dynamo/dynamo", "")
    assert path is None and pull is None and codebase == "ai-dynamo/dynamo"
    path, pull, codebase = route_review_source(
        "https://github.com/ai-dynamo/dynamo",
        "https://github.com/ai-dynamo/dynamo/pull/15279",
    )
    assert path is None
    assert pull == "ai-dynamo/dynamo#15279"
    assert codebase is None


def test_review_endpoint_rejects_paths_outside_the_allowed_root(monkeypatch):
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(Path.cwd()))
    response = client.post("/api/reviews", json={"repository_path": "/etc"})
    assert response.status_code == 400
    assert response.json()["detail"] == "Repository path is outside the allowed root"


def test_review_endpoint_returns_git_failure(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    response = client.post("/api/reviews", json={"repository_path": str(empty), "diff_source": "working"})
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "failed"
    assert body["findings"] == []
    assert body["errors"]


def test_review_requires_token_when_configured(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    git(repo, "commit", "--allow-empty", "-m", "init")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_API_TOKEN", "secret")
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
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_MAX_CONTEXT_FILES", "1")
    response = client.post("/api/reviews", json={"repository_path": str(repo), "diff_source": "working"})
    body = response.json()
    assert body["repository"]["file_count"] == 3
    assert body["repository"]["files"] == ["file0.py"]
    assert body["repository"]["files_truncated"] is True


def test_partial_status_when_one_agent_fails(tmp_path, monkeypatch):
    repo = init_repo(tmp_path / "repo")
    (repo / "app.py").write_text("def run():\n    try:\n        work()\n    except:\n        pass\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))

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


def test_workspace_mode_is_local_unless_hosted(monkeypatch):
    assert client.get("/api/workspace").json() == {"mode": "local", "local_reviews": True}
    monkeypatch.setenv("VERCEL", "1")
    assert client.get("/api/workspace").json() == {"mode": "hosted", "local_reviews": False}
    monkeypatch.setenv("TRISHUL_WORKSPACE", "local")
    assert client.get("/api/workspace").json()["mode"] == "local"


def test_review_policy_reports_the_large_change_limit(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / ".trishul.yml").write_text("large_change: 120\n")
    (repo / "app.py").write_text("value = 1\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "mock")
    result = asyncio.run(ReviewOrchestrator().review(str(repo), "staged"))
    assert result.policy.large_change == 120
