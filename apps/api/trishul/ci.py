from pathlib import Path
import fnmatch
import re

from .github import GitHubError, PullRequestSnapshot
from .schemas import CIJob, CISummary, ChangeSummary, Finding, ReviewBrief


_CODE = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".java", ".php", ".rs"}
_FAIL = {"failure", "timed_out", "cancelled", "action_required", "startup_failure"}
_SKIP = {"skipped", "neutral"}
_NAMED = {
    ".gitlab-ci.yml": "GitLab CI",
    "Jenkinsfile": "Jenkins",
    ".circleci/config.yml": "CircleCI",
    "azure-pipelines.yml": "Azure Pipelines",
}
_COVERAGE = "Coverage delta is unavailable. No coverage report was fetched."


def is_ci_path(path: str) -> bool:
    name = Path(path).name
    if path.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")):
        return True
    return path in _NAMED or name == "azure-pipelines.yml"


def gather_ci(
    repository: Path,
    change: ChangeSummary,
    snapshot: PullRequestSnapshot | None,
    github,
    findings: list[Finding] | None = None,
) -> ReviewBrief:
    notes: list[str] = []
    sources: dict[str, str] = {}
    runs: list[dict] = []
    fetched = False
    if snapshot is not None:
        sources, remote_note = _remote_sources(snapshot, github)
        if remote_note:
            notes.append(remote_note)
        if not sources:
            sources = _local_sources(repository)
            if sources:
                notes.append("GitHub workflow files were unavailable, so the local CI configuration was read instead.")
        fetched, observed, status_note = _remote_runs(snapshot, github)
        runs = observed
        if status_note:
            notes.append(status_note)
    else:
        sources = _local_sources(repository)
        notes.append("This review is not a GitHub commit, so no CI run was fetched. No pass or fail was assumed.")
    if not sources and not runs:
        notes.append("No CI configuration file was found.")
    annotated = _annotate(runs, snapshot, github)
    if runs:
        run_word = "check run" if len(runs) == 1 else "check runs"
        if annotated:
            notes.append(f"Read {len(runs)} {run_word} and annotations on {annotated} of them.")
        else:
            notes.append(f"Read {len(runs)} {run_word}.")
    jobs = _jobs(sources, runs, [item.path for item in change.files])
    if _untested_source(change):
        notes.append("The diff adds source without a test file. A green pipeline would not show that this new logic is tested.")
    ci = CISummary(available=fetched, note=" ".join(notes), jobs=jobs, coverage=_coverage_text(runs))
    verdict, justification = _verdict(ci, runs, change, findings or [])
    return ReviewBrief(ci=ci, verdict=verdict, justification=justification)


def brief_markdown(brief: ReviewBrief, findings: list[Finding]) -> str:
    job_lines = "\n".join(f"- **{job.name}** — {job.status}. {job.detail}" for job in brief.ci.jobs) or "- No jobs were read from CI configuration or a check run."
    grouped = {"Blocking": [], "Suggested": [], "Nitpick": []}
    for finding in findings:
        grouped[_bucket(finding)].append(f"- `{finding.file}:{finding.line}` {finding.title}. {finding.suggested_fix or finding.description}")
    sections = []
    for label in ("Blocking", "Suggested", "Nitpick"):
        body = "\n".join(grouped[label]) or "- None."
        sections.append(f"### {label}\n\n{body}")
    return (
        f"## CI/CD Summary\n\n{brief.ci.note}\n\n{job_lines}\n\n{brief.ci.coverage}\n\n"
        f"## Findings\n\n" + "\n\n".join(sections) + "\n\n"
        f"## Overall verdict\n\n**{brief.verdict}** — {brief.justification}"
    )


def parse_workflow(text: str) -> tuple[str, list[dict]]:
    triggers: list[str] = []
    jobs: list[dict] = []
    section = ""
    current: dict | None = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        key, _, value = stripped.partition(":")
        if indent == 0:
            section = key
            current = None
            if key == "on" and value.strip():
                triggers.append(value.strip().strip("'\""))
            continue
        if section == "on" and indent == 2 and key and not stripped.startswith("-"):
            triggers.append(key if not value.strip() else f"{key} ({value.strip()})")
        if section != "jobs":
            continue
        if indent == 2 and stripped.endswith(":") and " " not in key:
            current = {"name": key, "when": "", "paths": []}
            jobs.append(current)
            continue
        if current is None:
            continue
        if key == "name" and value.strip() and "paths" not in stripped:
            current["name"] = value.strip().strip("'\"")
        elif key == "if" and value.strip():
            current["when"] = value.strip().strip("'\"")
        elif stripped.startswith("- ") and current.get("collecting"):
            current["paths"].append(stripped[2:].strip("'\""))
        elif key == "paths":
            current["collecting"] = True
        elif not stripped.startswith("-"):
            current["collecting"] = False
    return ", ".join(triggers) or "trigger not specified", jobs


def _remote_sources(snapshot: PullRequestSnapshot, github) -> tuple[dict[str, str], str]:
    reader = getattr(github, "ci_sources", None)
    if not callable(reader):
        return {}, "CI configuration was not read from GitHub because this client cannot list workflow files."
    try:
        return reader(snapshot), ""
    except GitHubError as exc:
        return {}, f"CI configuration could not be read from GitHub: {exc}."


def _remote_runs(snapshot: PullRequestSnapshot, github) -> tuple[bool, list[dict], str]:
    reader = getattr(github, "commit_checks", None)
    if not callable(reader):
        return False, [], "CI run status was not fetched. No pass or fail was assumed."
    try:
        runs = reader(snapshot)
    except GitHubError as exc:
        return False, [], f"CI run status was not fetched: {exc}. No pass or fail was assumed."
    if not runs:
        return True, [], "The commit was queried and has no check runs."
    return True, runs, ""


def _local_sources(repository: Path) -> dict[str, str]:
    sources: dict[str, str] = {}
    workflow_dir = repository / ".github" / "workflows"
    candidates = []
    if workflow_dir.is_dir():
        candidates.extend(path for path in workflow_dir.iterdir() if path.suffix in {".yml", ".yaml"})
    for relative in _NAMED:
        candidates.append(repository / relative)
    for path in candidates:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        sources[path.relative_to(repository).as_posix()] = text
    return sources


def _jobs(sources: dict[str, str], runs: list[dict], changed: list[str]) -> list[CIJob]:
    jobs: list[CIJob] = []
    seen: set[str] = set()
    for run in runs:
        name = str(run.get("name") or "check")
        seen.add(name.lower())
        conclusion = str(run.get("conclusion") or "")
        status = str(run.get("status") or "")
        if conclusion in _FAIL:
            state = "failed"
        elif conclusion == "success":
            state = "passed"
        elif conclusion in _SKIP or status == "completed" and conclusion in _SKIP:
            state = "skipped"
        elif status and status != "completed":
            state = "unknown"
        else:
            state = "unknown"
        detail = _run_detail(run, state)
        jobs.append(CIJob(name=name, status=state, detail=detail))
    jobs.sort(key=lambda job: {"failed": 0, "unknown": 1, "passed": 2, "skipped": 3, "configured": 4}[job.status])
    for path, text in sources.items():
        if not path.startswith(".github/workflows/"):
            jobs.append(CIJob(name=path, status="configured", detail=f"{_NAMED.get(path, 'CI file')} is present. Its live run was not parsed from this file."))
            continue
        trigger, configured = parse_workflow(text)
        for job in configured:
            if job["name"].lower() in seen:
                continue
            detail = f"Configured in {path} on {trigger}."
            if job["when"]:
                detail += f" Condition: {job['when']}."
            if job["paths"] and not any(_path_match(changed_path, pattern) for changed_path in changed for pattern in job["paths"]):
                detail += " Path filters do not include this diff, so this job would not run for these files."
            jobs.append(CIJob(name=job["name"], status="configured", detail=detail))
    return jobs


def _annotate(runs: list[dict], snapshot: PullRequestSnapshot | None, github) -> int:
    reader = getattr(github, "check_annotations", None)
    if snapshot is None or not callable(reader):
        return 0
    fetched = 0
    for run in runs:
        output = run.get("output") if isinstance(run.get("output"), dict) else {}
        conclusion = str(run.get("conclusion") or "")
        count = output.get("annotations_count") or 0
        if conclusion not in _FAIL and not count:
            continue
        check_id = run.get("id")
        if not isinstance(check_id, int):
            continue
        try:
            notes = reader(snapshot, check_id)
        except GitHubError:
            continue
        if isinstance(notes, list) and notes:
            run["annotations"] = [item for item in notes if isinstance(item, dict)][:6]
            fetched += 1
    return fetched


def _output_lines(run: dict) -> list[str]:
    output = run.get("output") if isinstance(run.get("output"), dict) else {}
    lines: list[str] = []
    for key in ("summary", "text", "title"):
        for raw in str(output.get(key) or "").splitlines():
            text = raw.strip()
            if text and text not in lines:
                lines.append(text[:240])
            if len(lines) >= 3:
                return lines
    for note in run.get("annotations") or []:
        if not isinstance(note, dict):
            continue
        message = str(note.get("message") or note.get("title") or "").strip()
        if not message:
            continue
        path = note.get("path") or ""
        line = note.get("start_line") or ""
        location = f"{path}:{line} " if path else ""
        lines.append(f"{location}{message}"[:240])
        if len(lines) >= 6:
            break
    return lines


def _run_detail(run: dict, state: str) -> str:
    snippet = " ".join(_output_lines(run))[:700]
    if state == "failed":
        return snippet or "The check run failed. No annotation text was returned."
    if state == "skipped":
        return snippet or "The check run was skipped."
    if state == "unknown":
        return snippet or f"The check run status is {run.get('status') or 'unknown'} and was not treated as passed."
    return snippet or "The check run succeeded."


def _coverage_text(runs: list[dict]) -> str:
    for run in runs:
        blob = " ".join(_output_lines(run))
        match = re.search(r".{0,90}\bcover(?:age|ed)?\b.{0,90}", blob, re.IGNORECASE)
        if match:
            name = run.get("name") or "check"
            return f"Quoted from {name}: {match.group(0).strip()}"
    return _COVERAGE


def _verdict(ci: CISummary, runs: list[dict], change: ChangeSummary, findings: list[Finding]) -> tuple[str, str]:
    failed = [job for job in ci.jobs if job.status == "failed"]
    blocking = [item for item in findings if item.severity == "high"]
    if failed:
        names = ", ".join(job.name for job in failed[:3])
        return "Request Changes", f"{names} failed. {failed[0].detail}"
    if blocking:
        return "Request Changes", blocking[0].title + f" at {blocking[0].file}:{blocking[0].line}."
    if not ci.available:
        return "Comment", "CI status was not available, so this is not an approval."
    if _untested_source(change):
        return "Comment", "Checks that ran did not fail, but the diff adds source without a test file."
    if not runs:
        return "Comment", "The commit has no check runs, so a green build was not observed."
    return "Approve", "The check runs that completed succeeded, and this diff does not add untested source."


def _untested_source(change: ChangeSummary) -> bool:
    sources = [
        item.path
        for item in change.files
        if item.additions > 0 and Path(item.path).suffix.lower() in _CODE and not _is_test(item.path)
    ]
    if not sources:
        return False
    return not any(_is_test(item.path) for item in change.files)


def _is_test(path: str) -> bool:
    name = Path(path).name
    return (
        name.startswith("test_")
        or name.endswith(("_test.py", ".test.js", ".test.ts", ".spec.ts", ".spec.js"))
        or "/tests/" in f"/{path}"
        or path.startswith("tests/")
    )


def _path_match(path: str, pattern: str) -> bool:
    if fnmatch.fnmatch(path, pattern):
        return True
    return fnmatch.fnmatch(path, pattern.replace("**", "*"))


def _bucket(finding: Finding) -> str:
    if finding.severity == "high":
        return "Blocking"
    if finding.nit or finding.severity == "low":
        return "Nitpick"
    return "Suggested"
