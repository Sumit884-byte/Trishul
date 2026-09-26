import asyncio
import json
from pathlib import Path

from apps.api.trishul.agents import BugAgent, SecurityAgent
from apps.api.trishul.config import Settings
from apps.api.trishul.diff import change_from_patch
from apps.api.trishul.github import GitHubClient, PullRequestSnapshot, build_review_payloads, parse_pull_request
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.schemas import Finding, RepositorySummary
from tests.conftest import init_repo


def _patch() -> str:
    body = "def run():\n    try:\n        work()\n    except:\n        pass"
    lines = "\n".join(f"+{line}" for line in body.splitlines())
    return f"diff --git a/app.py b/app.py\n--- /dev/null\n+++ b/app.py\n@@ -0,0 +1,5 @@\n{lines}\n"


def _finding(**overrides) -> Finding:
    payload = {
        "severity": "high",
        "category": "bug",
        "file": "app.py",
        "line": 4,
        "title": "Bare except swallows all errors",
        "description": "Bare except hides the failure.",
        "evidence": "except:",
        "confidence": 0.9,
        "suggested_fix": "Catch a specific exception.",
        "agent": "Bug Agent",
    }
    payload.update(overrides)
    return Finding(**payload)


def test_parse_pull_request_accepts_url_short_form_and_number():
    assert parse_pull_request("https://github.com/acme/app/pull/7", None) == ("acme/app", 7)
    assert parse_pull_request("acme/app#7", None) == ("acme/app", 7)
    assert parse_pull_request("7", "acme/app") == ("acme/app", 7)


def test_review_payloads_comment_on_added_lines_and_keep_the_rest_in_the_body():
    payloads = build_review_payloads(
        "abc123",
        ["Bug Agent", "Security Agent"],
        [
            _finding(),
            _finding(file="missing.py", line=9, title="Off diff", agent="Security Agent", category="security"),
        ],
        {("app.py", 4)},
    )
    bug, security = payloads
    assert bug["comments"] == [
        {
            "path": "app.py",
            "line": 4,
            "side": "RIGHT",
            "body": bug["comments"][0]["body"],
        }
    ]
    assert "Bare except swallows all errors" in bug["comments"][0]["body"]
    assert "comments" not in security or security.get("comments") in (None, [])
    assert "Off diff" in security["body"]
    assert "found no issues" not in bug["body"]


def test_publisher_posts_one_review_per_agent():
    calls = []

    def runner(args, input=None):
        calls.append((args, input))
        if args[:2] == ["pr", "view"]:
            return json.dumps(
                {"number": 7, "url": "https://github.com/acme/app/pull/7", "headRefOid": "abc123", "headRefName": "feature"}
            )
        if args[:2] == ["pr", "diff"]:
            return _patch()
        return json.dumps({"html_url": "https://github.com/acme/app/pull/7#pullrequestreview-1"})

    settings = Settings(
        repository=Path("."),
        allowed_root=Path("."),
        max_context_files=12,
        llm_provider="mock",
        cors_origins=["http://127.0.0.1:8000"],
        api_token=None,
        openai_api_key=None,
        openai_base_url="https://example.invalid/v1",
        openai_model="test",
        github_repo="acme/app",
    )
    client = GitHubClient(runner)
    snapshot = client.load(Path("."), "7", settings)
    published = client.publish(
        snapshot,
        ["Bug Agent", "Security Agent"],
        [_finding()],
    )
    api_calls = [call for call in calls if call[0][0] == "api"]
    assert len(api_calls) == 2
    bodies = [json.loads(call[1])["body"] for call in api_calls]
    assert any("Bare except" in body or "issue" in body for body in bodies)
    assert any("found no issues" in body for body in bodies)
    assert published.pull_request == 7
    assert {item.agent for item in published.reviews} == {"Bug Agent", "Security Agent"}
    assert published.reviews[0].inline_comments == 1


def test_orchestrator_publishes_each_successful_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    repo = init_repo(tmp_path / "repo")
    change = change_from_patch(_patch(), "acme/app#7")
    snapshot = PullRequestSnapshot(
        repository="acme/app",
        number=7,
        url="https://github.com/acme/app/pull/7",
        commit="abc123",
        head_ref="feature",
        change=change,
        summary=RepositorySummary(name="app", branch="feature", commit="abc123", file_count=1, files=["app.py"]),
    )
    posted = {}

    class FakeGitHub:
        def load(self, repository, pull_request, settings):
            posted["request"] = pull_request
            return snapshot

        def publish(self, snapshot, agent_names, findings, walkthrough=None, profile="balanced"):
            posted["agents"] = agent_names
            posted["findings"] = findings
            from apps.api.trishul.schemas import GitHubPublish

            return GitHubPublish(repository="acme/app", pull_request=7, url=snapshot.url, reviews=[])

    orchestrator = ReviewOrchestrator([BugAgent(), SecurityAgent()], github=FakeGitHub())
    result = asyncio.run(orchestrator.review(str(repo), "working", pull_request="acme/app#7", publish=True))
    assert result.status == "completed"
    assert posted["request"] == "acme/app#7"
    assert posted["agents"] == ["Bug Agent", "Security Agent"]
    assert any(item.agent == "Bug Agent" and item.line == 4 for item in posted["findings"])
    assert result.github.pull_request == 7
    assert result.change.source == "acme/app#7"


def test_orchestrator_keeps_a_pull_request_review_local_until_publish_is_requested(tmp_path, monkeypatch):
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    repo = init_repo(tmp_path / "repo")
    change = change_from_patch(_patch(), "acme/app#7")
    snapshot = PullRequestSnapshot(
        repository="acme/app",
        number=7,
        url="https://github.com/acme/app/pull/7",
        commit="abc123",
        head_ref="feature",
        change=change,
        summary=RepositorySummary(name="app", branch="feature", commit="abc123", file_count=1, files=["app.py"]),
    )

    class FakeGitHub:
        def load(self, repository, pull_request, settings):
            return snapshot

        def publish(self, *args, **kwargs):
            raise AssertionError("review must not post to GitHub unless publish is requested")

    result = asyncio.run(ReviewOrchestrator([BugAgent(), SecurityAgent()], github=FakeGitHub()).review(str(repo), "working", pull_request="acme/app#7"))
    assert result.github is None
    assert result.status == "completed"
