import asyncio
from pathlib import Path

from apps.api.trishul.agents import BugAgent
from apps.api.trishul.diff import change_from_patch
from apps.api.trishul.github import build_review_payloads, comment_body
from apps.api.trishul.reviewconfig import apply_ignores, load_review_config
from apps.api.trishul.schemas import ChangeSummary, ChangedFile, Finding, RepositorySummary
from apps.api.trishul.walkthrough import build_walkthrough, walkthrough_markdown
from tests.conftest import init_repo


def _patch(path: str, body: str) -> str:
    lines = body.splitlines()
    hunk = "\n".join(f"+{line}" for line in lines)
    return f"diff --git a/{path} b/{path}\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{hunk}\n"


def test_bare_except_includes_a_committable_suggestion():
    change = ChangeSummary(source="working", patch=_patch("app.py", "def run():\n    try:\n        work()\n    except:\n        pass"))
    findings = asyncio.run(BugAgent().review(RepositorySummary(name="demo", branch="main"), change))
    bare = next(item for item in findings if item.title == "Bare except swallows all errors")
    assert bare.suggestion == "    except Exception as error:"
    assert "```suggestion" in comment_body(bare)


def test_walkthrough_summarizes_files_and_checks():
    change = change_from_patch(_patch("app.py", "def load_users():\n    return []"), "working")
    findings = [
        Finding(
            severity="high",
            category="security",
            file="app.py",
            line=1,
            title="Example",
            description="Example",
            evidence="Example",
            confidence=0.8,
            agent="Security Agent",
        )
    ]
    walkthrough = build_walkthrough(change, findings, ["dist/app.min.js"], "balanced")
    assert walkthrough.effort == "medium"
    assert walkthrough.files[0].notes == "Adds load_users"
    assert walkthrough.checks[0].passed is False
    markdown = walkthrough_markdown(walkthrough, findings)
    assert "```mermaid" in markdown
    assert "dist/app.min.js" in markdown


def test_ignore_patterns_drop_generated_files():
    change = ChangeSummary(
        source="working",
        files=[
            ChangedFile(path="app.py", status="added", additions=1),
            ChangedFile(path="dist/app.min.js", status="added", additions=1),
        ],
        additions=2,
        patch=_patch("app.py", "value = 1") + _patch("dist/app.min.js", "eval(input)"),
    )
    filtered, ignored = apply_ignores(change, ("dist/**", "*.min.js"))
    assert ignored == ["dist/app.min.js"]
    assert [item.path for item in filtered.files] == ["app.py"]
    assert "eval(input)" not in filtered.patch


def test_repository_config_sets_profile(tmp_path):
    repo = init_repo(tmp_path)
    (repo / ".trishul.yml").write_text("profile: chill\nignore:\n  - secret/**\n")
    config = load_review_config(repo)
    assert config.profile == "chill"
    assert "secret/**" in config.ignore
    assert "dist/**" in config.ignore


def test_nits_stay_out_of_inline_comments_unless_assertive():
    finding = Finding(
        severity="low",
        category="maintainability",
        file="app.py",
        line=1,
        title="Rename this",
        description="Nit",
        evidence="Nit",
        confidence=0.4,
        agent="Maintainability Agent",
        nit=True,
    )
    balanced = build_review_payloads("abc", ["Maintainability Agent"], [finding], {("app.py", 1)})
    assertive = build_review_payloads("abc", ["Maintainability Agent"], [finding], {("app.py", 1)}, profile="assertive")
    assert "comments" not in balanced[0]
    assert "nitpick" in balanced[0]["body"]
    assert assertive[0]["comments"][0]["line"] == 1
