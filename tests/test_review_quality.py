import asyncio

from apps.api.trishul.agents import MaintainabilityAgent, SecurityAgent, TestGapAgent
from apps.api.trishul.cli import proof_markdown
from apps.api.trishul.config import ConfigError
from apps.api.trishul.diff import _apply_patch_counts, added_lines
from apps.api.trishul.orchestrator import _review_status
from apps.api.trishul.readiness import calculate_readiness
from apps.api.trishul.reviewconfig import load_review_config
from apps.api.trishul.schemas import ChangeSummary, ChangedFile, Finding, RepositorySummary
from apps.api.trishul.verify import verify_findings

REPO = RepositorySummary(name="sample", branch="main")


def _change(path: str, body: str, additions: int | None = None) -> ChangeSummary:
    lines = body.splitlines()
    patch = (
        f"diff --git a/{path} b/{path}\n--- /dev/null\n+++ b/{path}\n"
        f"@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{line}\n" for line in lines)
    )
    return ChangeSummary(
        source="working",
        files=[ChangedFile(path=path, status="added", additions=additions if additions is not None else len(lines))],
        patch=patch,
    )


def test_test_gap_names_each_source_file_and_recognizes_go_and_rust_tests():
    go = ChangeSummary(
        source="working",
        files=[
            ChangedFile(path="app.go", status="added", additions=1),
            ChangedFile(path="other.go", status="added", additions=1),
        ],
        patch=(
            "diff --git a/app.go b/app.go\n--- /dev/null\n+++ b/app.go\n@@ -0,0 +1 @@\n+package app\n"
            "diff --git a/other.go b/other.go\n--- /dev/null\n+++ b/other.go\n@@ -0,0 +1 @@\n+package other\n"
        ),
    )
    findings = asyncio.run(TestGapAgent().review(REPO, go))
    assert [item.file for item in findings] == ["app.go", "other.go"]
    assert findings[0].evidence == "Added source file: app.go."
    assert "other.go" not in findings[0].evidence

    covered = ChangeSummary(
        source="working",
        files=[
            ChangedFile(path="app.go", status="added", additions=1),
            ChangedFile(path="app_test.go", status="added", additions=1),
            ChangedFile(path="lib.rs", status="added", additions=1),
            ChangedFile(path="lib_test.rs", status="added", additions=1),
            ChangedFile(path="orders.rb", status="added", additions=1),
            ChangedFile(path="orders_spec.rb", status="added", additions=1),
        ],
        patch="",
    )
    assert asyncio.run(TestGapAgent().review(REPO, covered)) == []
    rust = ChangeSummary(
        source="working",
        files=[
            ChangedFile(path="scheduler.rs", status="modified", additions=3),
            ChangedFile(path="queue.rs", status="modified", additions=1),
        ],
        patch=(
            "diff --git a/scheduler.rs b/scheduler.rs\n--- a/scheduler.rs\n+++ b/scheduler.rs\n@@ -1,2 +1,4 @@\n"
            "+fn admit() {}\n+#[test]\n+fn hard_pin_is_charged() {}\n"
            "diff --git a/queue.rs b/queue.rs\n--- a/queue.rs\n+++ b/queue.rs\n@@ -1 +1,2 @@\n+fn build() {}\n"
        ),
    )
    assert asyncio.run(TestGapAgent().review(REPO, rust)) == []


def test_medium_test_finding_is_penalized_once():
    finding = Finding(
        severity="medium", category="test", file="app.py", line=1,
        title="Changed source has no test update", description="d", evidence="e", confidence=0.7,
    )
    score, status, reasons = calculate_readiness([finding], None, [])
    assert score == 85
    assert status == "READY TO MERGE"
    assert reasons == ["Medium test finding: -15"]


def test_review_status_keeps_truncation_separate_from_agent_failure():
    assert _review_status([], False, False) == "completed"
    assert _review_status(["Diff patch was truncated before review."], True, True) == "completed"
    assert _review_status(["Bug Agent: boom"], True, True) == "partial"
    assert _review_status(["Bug Agent: boom"], False, False) == "failed"


def test_deleted_line_finding_is_kept_and_an_off_diff_line_is_dropped():
    change = ChangeSummary(
        source="working",
        files=[ChangedFile(path="app.py", status="modified", additions=0, deletions=1)],
        patch="diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -4,1 +4,0 @@\n-def gone():\n",
    )
    kept_finding = Finding(
        severity="low", category="maintainability", file="app.py", line=4,
        title="Removed helper", description="d", evidence="e", confidence=0.4,
    )
    invented = kept_finding.model_copy(update={"line": 9, "title": "Invented"})
    kept, summary = verify_findings([kept_finding, invented], change)
    assert [item.title for item in kept] == ["Removed helper"]
    assert summary.dropped == 1


def test_inline_yaml_lists_and_large_change(tmp_path):
    (tmp_path / ".trishul.yml").write_text('profile: assertive\nignore: ["secret/**", "*.snap"]\nlarge_change: 40\n')
    config = load_review_config(tmp_path)
    assert config.profile == "assertive"
    assert "secret/**" in config.ignore
    assert "*.snap" in config.ignore
    assert config.large_change == 40


def test_invalid_yaml_is_rejected(tmp_path):
    (tmp_path / ".trishul.yml").write_text("ignore: [\n")
    try:
        load_review_config(tmp_path)
    except ConfigError as exc:
        assert ".trishul.yml" in str(exc)
    else:
        raise AssertionError("invalid YAML was accepted")


def test_large_change_threshold_comes_from_the_agent():
    change = _change("app.py", "x = 1\ny = 2\n")
    assert asyncio.run(MaintainabilityAgent(large_change=2).review(REPO, change))
    assert asyncio.run(MaintainabilityAgent(large_change=300).review(REPO, change)) == []


def test_proof_sections_are_separate_lines():
    from apps.api.trishul.schemas import MergeReadiness, ReviewResponse

    review = ReviewResponse(
        repository=REPO,
        change=ChangeSummary(source="working", files=[ChangedFile(path="app.py", additions=1)], additions=1),
        status="completed",
        readiness=MergeReadiness(score=100, status="READY TO MERGE"),
    )
    proof = proof_markdown(review)
    assert "\n- Files: 1\n- Additions: 1\n- Deletions: 0\n" in proof


def test_authorization_rule_matches_auth_modules_by_filename():
    body = "def allow():\n    return True\n"
    assert asyncio.run(SecurityAgent().review(REPO, _change("app.py", body))) == []
    assert asyncio.run(SecurityAgent().review(REPO, _change("auth.py", body)))
    assert asyncio.run(SecurityAgent().review(REPO, _change("pkg/permissions.py", body)))
    assert asyncio.run(SecurityAgent().review(REPO, _change("auth_utils.py", body)))


def test_brace_loop_marks_the_rust_body_and_not_the_for_line():
    patch = (
        "diff --git a/lib.rs b/lib.rs\n--- a/lib.rs\n+++ b/lib.rs\n@@ -1,3 +1,6 @@\n"
        " fn run() {\n"
        "+    for item in items {\n"
        "+        work(item);\n"
        "+    }\n"
        " }\n"
    )
    lines = {line.text.strip(): line.in_loop for line in added_lines(patch)}
    assert lines["for item in items {"] is False
    assert lines["work(item);"] is True


def test_patch_only_file_keeps_added_status():
    patch = "diff --git a/app.py b/app.py\nnew file mode 100644\n--- /dev/null\n+++ b/app.py\n@@ -0,0 +1 @@\n+x = 1\n"
    files = _apply_patch_counts([], patch)
    assert files[0].status == "added"
    assert files[0].additions == 1
    assert files[0].deletions == 0
