import asyncio
import json

from apps.api.trishul.agents import BugAgent
from apps.api.trishul.diff import change_from_patch
from apps.api.trishul.github import GitHubClient, PullRequestSnapshot, _json_items
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.peers import consider_peers
from apps.api.trishul.schemas import Finding, GitHubPublish, RepositorySummary
from tests.conftest import init_repo
from tests.test_github import _patch


def _change():
    return change_from_patch(_patch(), "acme/app#7")


def test_agrees_with_a_line_cited_security_claim_and_rejects_the_rest():
    change = _change()
    arguments, findings = consider_peers(
        [
            {
                "author": "coderabbitai[bot]",
                "path": "app.py",
                "line": 4,
                "body": "**SQL injection**\n\nThis bare except hides a sql injection.\n\n```suggestion\n    except ValueError:\n        raise\n```",
            },
            {
                "author": "copilot-pull-request-reviewer[bot]",
                "path": "app.py",
                "line": 99,
                "body": "This is a bug on a line outside the diff.",
            },
            {
                "author": "someone",
                "path": "app.py",
                "line": 4,
                "body": "A human note about a bug.",
            },
            {
                "author": "trishul[bot]",
                "path": "app.py",
                "line": 4,
                "body": "Already our own security comment.",
            },
        ],
        change,
        [],
    )
    assert [item.stance for item in arguments] == ["agree", "disagree"]
    assert arguments[0].adopted is True
    assert arguments[0].tool == "CodeRabbit"
    assert arguments[1].reason.startswith("Copilot commented on app.py:99")
    assert len(findings) == 1
    assert findings[0].agent == "Peer review"
    assert findings[0].category == "security"
    assert findings[0].severity == "high"
    assert findings[0].suggestion is None
    assert "except:" in findings[0].evidence


def test_peer_adopts_a_behavior_claim_without_a_line_and_skips_comment_cleanup():
    change = _change()
    arguments, findings = consider_peers(
        [
            {
                "author": "coderabbitai[bot]",
                "path": "app.py",
                "line": None,
                "body": "The early return charges the prior worker without charging the pin. Handle this at Line 4.",
            },
            {
                "author": "dynamo-review-agent[bot]",
                "path": "app.py",
                "line": 4,
                "body": "An empty map defers the request, whereas the worker is still available.",
            },
            {
                "author": "dynamo-review-agent[bot]",
                "path": "app.py",
                "line": 4,
                "body": "Remove this test heading. The test name already states the regression.",
            },
        ],
        change,
        [],
    )
    assert [item.adopted for item in arguments] == [True, False, False]
    assert findings[0].category == "bug"
    assert findings[0].line == 4
    assert "Peer review" in arguments[1].reason
    assert "delete a comment" in arguments[2].reason


def test_agreement_does_not_duplicate_a_finding_on_the_same_line():
    change = _change()
    existing = Finding(
        severity="high",
        category="bug",
        file="app.py",
        line=4,
        title="Bare except swallows all errors",
        description="Bare except hides the failure.",
        evidence="except:",
        confidence=0.9,
        agent="Bug Agent",
    )
    arguments, findings = consider_peers(
        [
            {
                "author": "coderabbitai[bot]",
                "path": "app.py",
                "line": 4,
                "body": "This bare except is a bug.",
            }
        ],
        change,
        [existing],
    )
    assert findings == []
    assert arguments[0].stance == "agree"
    assert arguments[0].adopted is False
    assert "Bug Agent" in arguments[0].reason


def test_outside_comments_reads_paginated_review_comments():
    snapshot = PullRequestSnapshot(
        repository="acme/app",
        number=7,
        url="https://github.com/acme/app/pull/7",
        commit="abc123",
        head_ref="feature",
        change=_change(),
        summary=RepositorySummary(name="app", branch="feature"),
    )

    def runner(args, input=None):
        assert args[0] == "api"
        assert args[1] == "--paginate"
        return json.dumps(
            [
                {
                    "user": {"login": "coderabbitai[bot]"},
                    "path": "app.py",
                    "line": 4,
                    "body": "sql injection",
                }
            ]
        )

    comments = GitHubClient(runner).outside_comments(snapshot)
    assert comments == [{"author": "coderabbitai[bot]", "body": "sql injection", "path": "app.py", "line": 4, "diff_hunk": None}]
    assert len(_json_items('[{"a": 1}][{"b": 2}]')) == 2


def test_orchestrator_adopts_an_outside_claim_and_posts_it(tmp_path, monkeypatch):
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    repo = init_repo(tmp_path / "repo")
    snapshot = PullRequestSnapshot(
        repository="acme/app",
        number=7,
        url="https://github.com/acme/app/pull/7",
        commit="abc123",
        head_ref="feature",
        change=_change(),
        summary=RepositorySummary(name="app", branch="feature", commit="abc123", file_count=1, files=["app.py"]),
    )
    posted = {}

    class FakeGitHub:
        def load(self, repository, pull_request, settings):
            return snapshot

        def outside_comments(self, snapshot):
            return [
                {
                    "author": "coderabbitai[bot]",
                    "path": "app.py",
                    "line": 2,
                    "body": "Missing test coverage for this new function.",
                }
            ]

        def publish(self, snapshot, agent_names, findings, walkthrough=None, profile="balanced"):
            posted["agents"] = agent_names
            posted["findings"] = findings
            return GitHubPublish(repository="acme/app", pull_request=7, url=snapshot.url, reviews=[])

    result = asyncio.run(
        ReviewOrchestrator([BugAgent()], github=FakeGitHub()).review(str(repo), "working", pull_request="acme/app#7", publish=True)
    )
    peer = next(item for item in result.findings if item.agent == "Peer review")
    assert peer.category == "test"
    assert peer.line == 2
    assert result.peers[0].adopted is True
    assert posted["agents"][-1] == "Peer review"
    assert any(item.agent == "Peer review" for item in posted["findings"])
