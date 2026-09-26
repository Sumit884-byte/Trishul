import asyncio
import base64
import json

from apps.api.trishul.agents import DocsAgent
from apps.api.trishul.diff import change_from_patch
from apps.api.trishul.github import GitHubClient, GitHubError, PullRequestSnapshot
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.schemas import ChangeSummary, RepositorySummary
from apps.api.trishul.verify import verify_findings
from tests.conftest import git, init_repo

REPO = RepositorySummary(name="demo", branch="main")


def _patch(path: str, added: str, context: str = "") -> str:
    lines = [f" {context}"] if context else []
    lines.extend(f"+{line}" for line in added.splitlines())
    old = "-1,1" if context else "-0,0"
    body = "\n".join(lines)
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ {old} +1,{len(lines)} @@\n"
        f"{body}\n"
    )


def test_docs_agent_flags_a_requirement_the_file_still_denies():
    path = "docs/overview.md"
    added = "RDMA networking is required."
    document = "On a single node it selects CUDA IPC and no RDMA.\nRDMA networking is required.\n"
    change = change_from_patch(_patch(path, added, context="On a single node it selects CUDA IPC and no RDMA."), "working")
    change = change.model_copy(update={"documents": {path: document}})
    findings = asyncio.run(DocsAgent().review(REPO, change))
    assert len(findings) == 1
    assert findings[0].category == "documentation"
    assert findings[0].file == path
    assert findings[0].line == 2
    assert "rdma" in findings[0].title.lower()
    kept, summary = verify_findings(findings, change)
    assert summary.dropped == 0
    assert kept == findings


def test_docs_agent_flags_a_missing_anchor_and_keeps_a_real_one():
    missing = change_from_patch(
        _patch("guide.md", "See the [guide](#missing).", context="# Setup"),
        "working",
    ).model_copy(update={"documents": {"guide.md": "# Setup\nSee the [guide](#missing).\n"}})
    findings = asyncio.run(DocsAgent().review(REPO, missing))
    assert len(findings) == 1
    assert findings[0].title == "Broken documentation link"
    assert findings[0].line == 2

    present = change_from_patch(
        _patch("guide.md", "See the [guide](#setup).", context="# Setup"),
        "working",
    ).model_copy(update={"documents": {"guide.md": "# Setup\nSee the [guide](#setup).\n"}})
    assert asyncio.run(DocsAgent().review(REPO, present)) == []


def test_docs_agent_skips_a_python_diff():
    change = change_from_patch(
        "diff --git a/app.py b/app.py\n--- /dev/null\n+++ b/app.py\n@@ -0,0 +1 @@\n+value = 1\n",
        "working",
    )
    selected, reason = DocsAgent().assign(change)
    assert selected is False
    assert "documentation" in reason


def test_local_markdown_review_reads_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "mock")
    repo = init_repo(tmp_path)
    (repo / "guide.md").write_text("Transfer uses no RDMA.\nRDMA networking is required.\n")
    git(repo, "add", "guide.md")
    result = asyncio.run(ReviewOrchestrator([DocsAgent()]).review(str(repo), "staged"))
    assert result.status == "completed"
    assert any(item.category == "documentation" and item.line == 2 for item in result.findings)


def test_fetch_text_decodes_a_pull_request_file():
    text = "# Setup\nRDMA networking is required.\n"
    snapshot = PullRequestSnapshot(
        repository="acme/app",
        number=7,
        url="https://github.com/acme/app/pull/7",
        commit="abc123",
        head_ref="feature",
        change=ChangeSummary(source="acme/app#7"),
        summary=RepositorySummary(name="app", branch="feature"),
    )

    def runner(args, input=None):
        assert args[0] == "api"
        assert args[1] == "repos/acme/app/contents/docs/overview.md?ref=abc123"
        return json.dumps({"encoding": "base64", "content": base64.b64encode(text.encode()).decode()})

    assert GitHubClient(runner=runner).fetch_text(snapshot, "docs/overview.md") == text


def test_a_failed_document_fetch_does_not_fail_the_review(tmp_path, monkeypatch):
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    repo = init_repo(tmp_path)
    patch = _patch("docs/overview.md", "RDMA networking is required.", context="Transfer uses no RDMA.")
    snapshot = PullRequestSnapshot(
        repository="acme/app",
        number=7,
        url="https://github.com/acme/app/pull/7",
        commit="abc123",
        head_ref="feature",
        change=change_from_patch(patch, "acme/app#7"),
        summary=RepositorySummary(name="app", branch="feature", files=["docs/overview.md"]),
    )

    class FakeGitHub:
        def load(self, repository, pull_request, settings):
            return snapshot

        def fetch_text(self, snapshot, path):
            raise GitHubError("missing")

        def publish(self, snapshot, agent_names, findings, walkthrough=None, profile="balanced"):
            from apps.api.trishul.schemas import GitHubPublish

            return GitHubPublish(repository="acme/app", pull_request=7, url=snapshot.url, reviews=[])

    result = asyncio.run(
        ReviewOrchestrator([DocsAgent()], github=FakeGitHub()).review(str(repo), "working", pull_request="acme/app#7")
    )
    assert result.status == "completed"
    assert result.findings == []
