from dataclasses import dataclass
from pathlib import Path
import json
import re
import subprocess

from .config import Settings
from .diff import added_lines, change_from_patch
from .schemas import AgentReviewPost, ChangeSummary, Finding, GitHubPublish, RepositorySummary, Walkthrough
from .walkthrough import walkthrough_markdown


class GitHubError(Exception):
    pass


_PR_URL = re.compile(r"github\.com[:/](?P<owner>[^/]+)/(?P<repo>[^/#]+)/pull/(?P<number>\d+)")
_PR_SHORT = re.compile(r"(?P<owner>[^/\s]+)/(?P<repo>[^#\s]+)#(?P<number>\d+)")
_REMOTE = re.compile(r"github\.com[:/](?P<owner>[^/:]+)/(?P<repo>[^/\s]+?)(?:\.git)?/?$")
_REPO = re.compile(r"[^/\s]+/[^/\s]+")
_MAX_INLINE = 20


@dataclass(frozen=True)
class PullRequestSnapshot:
    repository: str
    number: int
    url: str
    commit: str
    head_ref: str
    change: ChangeSummary
    summary: RepositorySummary


def parse_pull_request(value: str, fallback_repo: str | None) -> tuple[str, int]:
    text = value.strip().removesuffix(".git")
    match = _PR_URL.search(text) or _PR_SHORT.fullmatch(text)
    if match:
        return f"{match.group('owner')}/{match.group('repo')}", int(match.group("number"))
    if text.isdigit():
        if not fallback_repo or not _REPO.fullmatch(fallback_repo):
            raise GitHubError("Set CODELENS_GITHUB_REPO or a GitHub remote to review a pull request number")
        return fallback_repo, int(text)
    raise GitHubError("Pull request must be a GitHub URL, owner/repo#123, or a pull request number")


def git_remote_repo(repository: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=repository,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    match = _REMOTE.search(result.stdout.strip())
    if not match:
        return None
    return f"{match.group('owner')}/{match.group('repo')}"


def comment_body(finding: Finding) -> str:
    fix = finding.suggested_fix or "Needs a human decision."
    body = (
        f"**{finding.severity.upper()} · {finding.title}**\n\n"
        f"{finding.description}\n\n"
        f"Evidence: {finding.evidence}\n\n"
        f"Suggested fix: {fix}"
    )
    if finding.suggestion:
        body += f"\n\n```suggestion\n{finding.suggestion}\n```"
    return body


def build_review_payloads(
    commit: str,
    agent_names: list[str],
    findings: list[Finding],
    commentable: set[tuple[str, int]],
    profile: str = "balanced",
) -> list[dict]:
    payloads = []
    for name in agent_names:
        owned = [finding for finding in findings if finding.agent == name]
        inline_findings = owned if profile == "assertive" else [finding for finding in owned if not finding.nit]
        inline: dict[tuple[str, int], list[Finding]] = {}
        overflow: list[Finding] = []
        for finding in inline_findings:
            key = (finding.file, finding.line)
            if key in commentable and len(inline) < _MAX_INLINE:
                inline.setdefault(key, []).append(finding)
            elif key in commentable and any(key == existing for existing in inline):
                inline[key].append(finding)
            else:
                overflow.append(finding)
        comments = [
            {"path": path, "line": line, "side": "RIGHT", "body": "\n\n".join(comment_body(item) for item in group)}
            for (path, line), group in inline.items()
        ]
        if not owned:
            body = f"**{name}** reviewed this pull request and found no issues."
        elif not inline_findings:
            body = f"**{name}** left {len(owned)} nitpick(s) in the walkthrough."
        else:
            body = f"**{name}** found {len(inline_findings)} issue(s)."
            if overflow:
                extra = "\n\n".join(comment_body(item) for item in overflow)
                body = f"{body}\n\nThese findings are not attached to a changed line:\n\n{extra}"
        payload = {"commit_id": commit, "event": "COMMENT", "body": body, "agent": name}
        if comments:
            payload["comments"] = comments
        payloads.append(payload)
    return payloads


class GitHubClient:
    def __init__(self, runner=None):
        self.runner = runner or _run_gh

    def load(self, repository: Path, pull_request: str, settings: Settings) -> PullRequestSnapshot:
        fallback = settings.github_repo or git_remote_repo(repository)
        repo, number = parse_pull_request(pull_request, fallback)
        view = json.loads(
            self.runner(
                [
                    "pr",
                    "view",
                    str(number),
                    "--repo",
                    repo,
                    "--json",
                    "number,url,headRefOid,headRefName,title",
                ]
            )
        )
        patch = self.runner(["pr", "diff", str(number), "--repo", repo])
        commit = str(view["headRefOid"])
        head_ref = str(view.get("headRefName") or "pull-request")
        change = change_from_patch(patch, f"{repo}#{number}")
        files = [item.path for item in change.files]
        summary = RepositorySummary(
            name=repo.split("/", 1)[1],
            branch=head_ref,
            commit=commit[:7],
            files=sorted(files),
            file_count=len(files),
        )
        return PullRequestSnapshot(
            repository=repo,
            number=int(view.get("number") or number),
            url=str(view.get("url") or f"https://github.com/{repo}/pull/{number}"),
            commit=commit,
            head_ref=head_ref,
            change=change,
            summary=summary,
        )

    def publish(
        self,
        snapshot: PullRequestSnapshot,
        agent_names: list[str],
        findings: list[Finding],
        walkthrough: Walkthrough | None = None,
        profile: str = "balanced",
    ) -> GitHubPublish:
        commentable = {(line.path, line.line) for line in added_lines(snapshot.change.patch)}
        payloads = build_review_payloads(snapshot.commit, agent_names, findings, commentable, profile)
        if walkthrough is not None:
            payloads.insert(
                0,
                {
                    "commit_id": snapshot.commit,
                    "event": "COMMENT",
                    "body": walkthrough_markdown(walkthrough, findings),
                    "agent": "Walkthrough",
                },
            )
        reviews: list[AgentReviewPost] = []
        errors: list[str] = []
        for payload in payloads:
            agent = payload.pop("agent")
            try:
                created = json.loads(
                    self.runner(
                        [
                            "api",
                            "--method",
                            "POST",
                            f"repos/{snapshot.repository}/pulls/{snapshot.number}/reviews",
                            "--input",
                            "-",
                        ],
                        input=json.dumps(payload),
                    )
                )
            except GitHubError as exc:
                errors.append(f"{agent}: {exc}")
                continue
            url = created.get("html_url")
            reviews.append(
                AgentReviewPost(
                    agent=agent,
                    url=url if isinstance(url, str) else None,
                    inline_comments=len(payload.get("comments", [])),
                )
            )
        return GitHubPublish(
            repository=snapshot.repository,
            pull_request=snapshot.number,
            url=snapshot.url,
            reviews=reviews,
            errors=errors,
        )


def _run_gh(args: list[str], input: str | None = None) -> str:
    try:
        result = subprocess.run(["gh", *args], input=input, capture_output=True, text=True, timeout=45)
    except FileNotFoundError as exc:
        raise GitHubError("GitHub CLI (gh) is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitHubError("GitHub CLI timed out") from exc
    except OSError as exc:
        raise GitHubError(f"GitHub CLI failed: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "gh command failed").strip()
        raise GitHubError(detail)
    return result.stdout
