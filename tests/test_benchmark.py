import asyncio
from pathlib import Path

from apps.api.trishul.agents import BugAgent, PerformanceAgent, SecurityAgent, TestGapAgent
from apps.api.trishul.config import get_settings
from apps.api.trishul.diff import DiffParser
from apps.api.trishul.factory import build_agents
from apps.api.trishul.schemas import ChangeSummary, ChangedFile, RepositorySummary
from apps.api.trishul.verify import verify_findings
from tests.conftest import git, init_repo

SAMPLE = Path("examples/sample_app/app.py")
REPO = RepositorySummary(name="sample", branch="main")

EXPECTED_SAMPLE_TITLES = {
    "Bare except swallows all errors",
    "Dynamic code execution via eval",
    "Shell command enabled",
    "Hardcoded credential",
    "SQL query built from formatted input",
    "Blocking sleep inside a loop",
    "Changed source has no test update",
}


def _review(change: ChangeSummary) -> list:
    findings = []
    for agent in build_agents(get_settings()):
        findings.extend(asyncio.run(agent.review(REPO, change)))
    kept, summary = verify_findings(findings, change)
    assert summary.dropped == 0
    return kept


def test_sample_app_benchmark(tmp_path, monkeypatch):
    monkeypatch.setenv("CODELENS_LLM_PROVIDER", "mock")
    repo = init_repo(tmp_path)
    (repo / "app.py").write_text(SAMPLE.read_text())
    git(repo, "add", "app.py")
    change = DiffParser().parse(str(repo), "staged")
    titles = {finding.title for finding in _review(change)}
    assert titles == EXPECTED_SAMPLE_TITLES


def test_clean_change_with_tests_has_no_findings():
    app = "def add(left, right):\n    return left + right\n"
    test = "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
    change = ChangeSummary(
        source="staged",
        files=[
            ChangedFile(path="app.py", status="added", additions=2),
            ChangedFile(path="tests/test_app.py", status="added", additions=4),
        ],
        patch=(
            "diff --git a/app.py b/app.py\n--- /dev/null\n+++ b/app.py\n@@ -0,0 +1,2 @@\n"
            "+def add(left, right):\n+    return left + right\n"
            "diff --git a/tests/test_app.py b/tests/test_app.py\n--- /dev/null\n+++ b/tests/test_app.py\n@@ -0,0 +1,4 @@\n"
            "+from app import add\n+\n+def test_add():\n+    assert add(1, 2) == 3\n"
        ),
    )
    findings = []
    for agent in (BugAgent(), SecurityAgent(), PerformanceAgent(), TestGapAgent()):
        findings.extend(asyncio.run(agent.review(REPO, change)))
    assert findings == []


def test_commented_secret_is_not_a_finding():
    change = ChangeSummary(
        source="working",
        patch="diff --git a/app.py b/app.py\n--- /dev/null\n+++ b/app.py\n@@ -0,0 +1 @@\n+# api_token = \"abcdefghijklmnop\"\n",
        files=[ChangedFile(path="app.py", status="added", additions=1)],
    )
    assert asyncio.run(SecurityAgent().review(REPO, change)) == []
