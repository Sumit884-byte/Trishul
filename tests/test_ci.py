from apps.api.trishul.ci import gather_ci, parse_workflow
from apps.api.trishul.github import GitHubError, PullRequestSnapshot
from apps.api.trishul.schemas import ChangeSummary, ChangedFile, Finding, RepositorySummary
from apps.api.trishul.walkthrough import build_walkthrough, walkthrough_markdown


WORKFLOW = """
name: CI
on:
  pull_request:
  push:
    branches: [main]
jobs:
  test:
    if: github.event.pull_request.draft == false
    runs-on: ubuntu-latest
  lint:
    name: Lint
    paths:
      - apps/**
"""


def _change(*paths: str) -> ChangeSummary:
    return ChangeSummary(
        source="working",
        files=[ChangedFile(path=path, status="added", additions=3) for path in paths],
        additions=3 * len(paths),
    )


def _snapshot() -> PullRequestSnapshot:
    return PullRequestSnapshot(
        repository="acme/app",
        number=7,
        url="https://github.com/acme/app/pull/7",
        commit="abc123",
        head_ref="feature",
        change=_change("apps/api/trishul/ci.py"),
        summary=RepositorySummary(name="app", branch="feature"),
    )


def _finding() -> Finding:
    return Finding(
        severity="high",
        category="bug",
        file="apps/api/trishul/ci.py",
        line=4,
        title="Bare except swallows all errors",
        description="The handler hides the failure.",
        evidence="except:",
        confidence=0.9,
        suggested_fix="Catch Exception.",
    )


def test_workflow_parser_reads_triggers_conditions_and_path_filters():
    trigger, jobs = parse_workflow(WORKFLOW)
    assert "pull_request" in trigger
    assert "push" in trigger
    test = next(job for job in jobs if job["name"] == "test")
    assert "draft" in test["when"]
    lint = next(job for job in jobs if job["name"] == "Lint")
    assert lint["paths"] == ["apps/**"]


def test_failed_check_requests_changes_and_quotes_the_failure():
    class GitHub:
        def ci_sources(self, snapshot):
            return {".github/workflows/ci.yml": WORKFLOW}

        def commit_checks(self, snapshot):
            return [{"name": "test", "status": "completed", "conclusion": "failure", "output": {"summary": "tests/test_ci.py::test_workflow failed: AssertionError"}}]

    brief = gather_ci(__import__("pathlib").Path("."), _change("apps/api/trishul/ci.py", "tests/test_ci.py"), _snapshot(), GitHub(), [])
    assert brief.ci.available is True
    failed = next(job for job in brief.ci.jobs if job.name == "test")
    assert failed.status == "failed"
    assert "AssertionError" in failed.detail
    assert brief.verdict == "Request Changes"
    assert "passed" not in brief.justification.lower()
    assert "Coverage delta is unavailable" in brief.ci.coverage


def test_local_review_does_not_invent_a_green_pipeline(tmp_path):
    workflow = tmp_path / ".github" / "workflows"
    workflow.mkdir(parents=True)
    (workflow / "ci.yml").write_text(WORKFLOW)
    brief = gather_ci(tmp_path, _change("apps/api/trishul/ci.py"), None, object(), [])
    assert brief.ci.available is False
    assert brief.verdict == "Comment"
    assert "no CI run was fetched" in brief.ci.note
    assert any(job.name == "Lint" and "would not run" not in job.detail for job in brief.ci.jobs)
    skipped = next(job for job in brief.ci.jobs if job.name == "test")
    assert "Condition:" in skipped.detail


def test_path_filter_is_called_out_when_the_diff_misses_it(tmp_path):
    workflow = tmp_path / ".github" / "workflows"
    workflow.mkdir(parents=True)
    (workflow / "ci.yml").write_text(WORKFLOW)
    brief = gather_ci(tmp_path, _change("docs/overview.md"), None, object(), [])
    lint = next(job for job in brief.ci.jobs if job.name == "Lint")
    assert "would not run" in lint.detail


def test_successful_checks_approve_only_when_source_is_tested():
    class GitHub:
        def ci_sources(self, snapshot):
            return {}

        def commit_checks(self, snapshot):
            return [{"name": "test", "status": "completed", "conclusion": "success", "output": {}}]

    tested = gather_ci(__import__("pathlib").Path("."), _change("apps/api/trishul/ci.py", "tests/test_ci.py"), _snapshot(), GitHub(), [])
    assert tested.verdict == "Approve"
    untested = gather_ci(__import__("pathlib").Path("."), _change("apps/api/trishul/ci.py"), _snapshot(), GitHub(), [])
    assert untested.verdict == "Comment"
    assert "without a test file" in untested.justification


def test_a_high_finding_requests_changes_even_when_checks_passed():
    class GitHub:
        def ci_sources(self, snapshot):
            return {}

        def commit_checks(self, snapshot):
            return [{"name": "test", "status": "completed", "conclusion": "success", "output": {}}]

    brief = gather_ci(
        __import__("pathlib").Path("."),
        _change("apps/api/trishul/ci.py", "tests/test_ci.py"),
        _snapshot(),
        GitHub(),
        [_finding()],
    )
    assert brief.verdict == "Request Changes"
    markdown = walkthrough_markdown(build_walkthrough(_change("apps/api/trishul/ci.py"), [_finding()], [], "balanced"), [_finding()], brief)
    assert "## CI/CD Summary" in markdown
    assert "### Blocking" in markdown
    assert "Bare except" in markdown
    assert "**Request Changes**" in markdown


def test_failed_annotations_and_coverage_are_quoted():
    class GitHub:
        def ci_sources(self, snapshot):
            return {}

        def commit_checks(self, snapshot):
            return [
                {
                    "id": 9,
                    "name": "test",
                    "status": "completed",
                    "conclusion": "failure",
                    "output": {"summary": "", "annotations_count": 1},
                },
                {
                    "id": 10,
                    "name": "coverage",
                    "status": "completed",
                    "conclusion": "success",
                    "output": {"summary": "Coverage stayed at 81 percent."},
                },
            ]

        def check_annotations(self, snapshot, check_id):
            assert check_id == 9
            return [{"path": "apps/api/trishul/ci.py", "start_line": 4, "message": "AssertionError: expected draft filter"}]

    brief = gather_ci(__import__("pathlib").Path("."), _change("apps/api/trishul/ci.py", "tests/test_ci.py"), _snapshot(), GitHub(), [])
    failed = next(job for job in brief.ci.jobs if job.name == "test")
    assert "AssertionError: expected draft filter" in failed.detail
    assert "apps/api/trishul/ci.py:4" in failed.detail
    assert "annotations on 1" in brief.ci.note
    assert "81 percent" in brief.ci.coverage
    assert brief.ci.jobs[0].status == "failed"


def test_a_github_error_is_stated_instead_of_guessing(tmp_path):
    class GitHub:
        def ci_sources(self, snapshot):
            raise GitHubError("bad credentials")

        def commit_checks(self, snapshot):
            raise GitHubError("bad credentials")

    brief = gather_ci(tmp_path, _change("README.md"), _snapshot(), GitHub(), [])
    assert brief.ci.available is False
    assert "bad credentials" in brief.ci.note
    assert brief.verdict == "Comment"
