from dataclasses import dataclass
from pathlib import Path
import base64
import json
import os
import re
import subprocess
import tempfile
from urllib.parse import quote

import httpx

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
_CI_HINTS = ("test", "ci", "lint", "docs", "dco", "link", "coverage", "pre-commit", "pre-merge", "pull")


_SOURCE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".java", ".php", ".rs", ".md", ".mdx", ".rst"}
_SKIPPED_TREE = ("node_modules/", "vendor/", "dist/", "build/", ".git/", "coverage/", "__pycache__/")


def _reviewable(path: str) -> bool:
    lowered = f"{path.lower()}/"
    if any(part in lowered for part in _SKIPPED_TREE):
        return False
    return Path(path).suffix.lower() in _SOURCE_SUFFIXES


def _tree_rank(path: str) -> tuple[int, str]:
    name = Path(path).name
    test = name.startswith(("test_", "spec.")) or name.endswith((".test.js", ".test.ts", ".spec.ts", ".spec.js", "_test.py"))
    return (1 if test or "/test" in f"/{path}" else 0, path)


def _ci_rank(path: str) -> tuple[int, str]:
    name = path.lower()
    return (0 if any(hint in name for hint in _CI_HINTS) else 1, name)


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
            raise GitHubError("Set TRISHUL_GITHUB_REPO or a GitHub remote to review a pull request number")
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

    def load_codebase(self, slug: str) -> tuple[ChangeSummary, RepositorySummary, str]:
        from .agents import DOC_SUFFIXES
        from .diff import patch_from_files

        meta = json.loads(self.runner(["api", f"repos/{slug}"]))
        if not isinstance(meta, dict) or not isinstance(meta.get("default_branch"), str):
            raise GitHubError(f"GitHub did not return a repository for {slug}")
        branch = meta["default_branch"]
        ref = quote(branch, safe="")
        head = json.loads(self.runner(["api", f"repos/{slug}/commits/{ref}"]))
        commit = head.get("sha") if isinstance(head, dict) else None
        if not isinstance(commit, str) or not commit:
            raise GitHubError(f"GitHub did not return the latest commit for {slug}")
        tree = json.loads(self.runner(["api", f"repos/{slug}/git/trees/{quote(commit, safe='')}?recursive=1"]))
        if not isinstance(tree, dict):
            raise GitHubError(f"GitHub did not return the file tree for {slug}")
        paths = sorted(
            (
                item["path"]
                for item in tree.get("tree", [])
                if isinstance(item, dict) and item.get("type") == "blob" and isinstance(item.get("path"), str) and _reviewable(item["path"])
            ),
            key=_tree_rank,
        )
        chosen: list[tuple[str, str]] = []
        documents: dict[str, str] = {}
        for path in paths:
            if len(chosen) >= 40:
                break
            text = self._read_blob(slug, path, branch)
            if text is None:
                continue
            chosen.append((path, text))
            if Path(path).suffix.lower() in DOC_SUFFIXES:
                documents[path] = text
        if not chosen:
            raise GitHubError(f"No reviewable source files were found in {slug}")
        change = change_from_patch(patch_from_files(chosen), f"{slug}@{branch}")
        if len(paths) > len(chosen) or tree.get("truncated"):
            change = change.model_copy(update={"truncated": True})
        if documents:
            change = change.model_copy(update={"documents": documents})
        summary = RepositorySummary(
            name=slug.split("/", 1)[1],
            branch=branch,
            commit=commit[:7],
            files=[path for path, _text in chosen],
            file_count=len(chosen),
            files_truncated=len(paths) > len(chosen) or bool(tree.get("truncated")),
        )
        return change, summary, commit

    def materialize_file(self, slug: str, relative: str) -> Path:
        parts = Path(relative).parts
        if not relative or relative.startswith("/") or ".." in parts:
            raise GitHubError("Finding file is outside the repository")
        meta = json.loads(self.runner(["api", f"repos/{slug}"]))
        branch = meta.get("default_branch") if isinstance(meta, dict) else None
        if not isinstance(branch, str) or not branch:
            raise GitHubError(f"GitHub did not return a repository for {slug}")
        text = self._read_blob(slug, relative, branch)
        if text is None:
            raise GitHubError(f"Could not read {relative} from {slug}")
        root = Path(tempfile.mkdtemp(prefix="trishul-remote-"))
        target = (root / relative).resolve()
        if root.resolve() not in target.parents:
            raise GitHubError("Finding file is outside the repository")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return root

    def _read_blob(self, slug: str, path: str, ref: str) -> str | None:
        safe_path = quote(path, safe="/")
        safe_ref = quote(ref, safe="")
        try:
            raw = self.runner(["api", f"repos/{slug}/contents/{safe_path}?ref={safe_ref}"])
        except GitHubError:
            return None
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("encoding") != "base64" or not isinstance(payload.get("content"), str):
            return None
        try:
            text = base64.b64decode(payload["content"]).decode("utf-8", "replace")
        except (ValueError, UnicodeError):
            return None
        if "\x00" in text or len(text) > 60_000:
            return None
        return text

    def fetch_text(self, snapshot: PullRequestSnapshot, path: str) -> str:
        safe_path = quote(path, safe="/")
        raw = self.runner(
            [
                "api",
                f"repos/{snapshot.repository}/contents/{safe_path}?ref={snapshot.commit}",
            ]
        )
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("encoding") != "base64" or not isinstance(payload.get("content"), str):
            raise GitHubError(f"Could not read {path} from the pull request")
        try:
            text = base64.b64decode(payload["content"]).decode("utf-8", "replace")
        except (ValueError, UnicodeError) as exc:
            raise GitHubError(f"Could not read {path} from the pull request") from exc
        if len(text) > 200_000:
            raise GitHubError(f"{path} is too large to review as documentation")
        return text

    def ci_sources(self, snapshot: PullRequestSnapshot) -> dict[str, str]:
        from .ci import is_ci_path

        raw = self.runner(["api", f"repos/{snapshot.repository}/git/trees/{snapshot.commit}?recursive=1"])
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise GitHubError("GitHub did not return a repository tree")
        if payload.get("truncated"):
            raise GitHubError("The repository tree was truncated before CI files could be listed")
        paths = [
            item["path"]
            for item in payload.get("tree", [])
            if isinstance(item, dict) and item.get("type") == "blob" and isinstance(item.get("path"), str) and is_ci_path(item["path"])
        ]
        ranked = sorted(paths, key=_ci_rank)
        return {path: self.fetch_text(snapshot, path) for path in ranked[:16]}

    def commit_checks(self, snapshot: PullRequestSnapshot) -> list[dict]:
        runs: list[dict] = []
        for page in range(1, 4):
            raw = self.runner(
                [
                    "api",
                    f"repos/{snapshot.repository}/commits/{snapshot.commit}/check-runs?per_page=100&page={page}",
                ]
            )
            payload = json.loads(raw)
            batch = payload.get("check_runs") if isinstance(payload, dict) else None
            if not isinstance(batch, list):
                raise GitHubError("GitHub did not return check runs")
            runs.extend(item for item in batch if isinstance(item, dict))
            if len(batch) < 100:
                break
        return runs

    def check_annotations(self, snapshot: PullRequestSnapshot, check_id: int) -> list[dict]:
        raw = self.runner(["api", f"repos/{snapshot.repository}/check-runs/{check_id}/annotations"])
        payload = json.loads(raw)
        if not isinstance(payload, list):
            raise GitHubError("GitHub did not return check annotations")
        return [item for item in payload if isinstance(item, dict)]

    def publish(
        self,
        snapshot: PullRequestSnapshot,
        agent_names: list[str],
        findings: list[Finding],
        walkthrough: Walkthrough | None = None,
        profile: str = "balanced",
        brief=None,
    ) -> GitHubPublish:
        commentable = {(line.path, line.line) for line in added_lines(snapshot.change.patch)}
        payloads = build_review_payloads(snapshot.commit, agent_names, findings, commentable, profile)
        if walkthrough is not None:
            payloads.insert(
                0,
                {
                    "commit_id": snapshot.commit,
                    "event": "COMMENT",
                    "body": walkthrough_markdown(walkthrough, findings, brief),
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

    def outside_comments(self, snapshot: PullRequestSnapshot) -> list[dict]:
        raw = self.runner(
            [
                "api",
                "--paginate",
                f"repos/{snapshot.repository}/pulls/{snapshot.number}/comments",
            ]
        )
        comments = []
        for item in _json_items(raw):
            user = item.get("user") if isinstance(item.get("user"), dict) else {}
            line = next(
                (
                    item.get(key)
                    for key in ("line", "original_line", "start_line", "original_start_line")
                    if isinstance(item.get(key), int)
                ),
                None,
            )
            hunk = item.get("diff_hunk")
            comments.append(
                {
                    "author": str(user.get("login") or ""),
                    "body": str(item.get("body") or ""),
                    "path": item.get("path") if isinstance(item.get("path"), str) else None,
                    "line": line,
                    "diff_hunk": hunk if isinstance(hunk, str) else None,
                }
            )
        return comments


def _json_items(raw: str) -> list[dict]:
    text = raw.strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = []
        decoder = json.JSONDecoder()
        index = 0
        while index < len(text):
            while index < len(text) and text[index].isspace():
                index += 1
            if index >= len(text):
                break
            item, index = decoder.raw_decode(text, index)
            parsed.append(item)
    if isinstance(parsed, dict):
        parsed = [parsed]
    items: list[dict] = []
    for item in parsed:
        if isinstance(item, list):
            items.extend(entry for entry in item if isinstance(entry, dict))
        elif isinstance(item, dict):
            items.append(item)
    return items


def _run_gh(args: list[str], input: str | None = None) -> str:
    try:
        result = subprocess.run(["gh", *args], input=input, capture_output=True, text=True, timeout=45)
    except FileNotFoundError as exc:
        # Vercel and other serverless runtimes do not ship with the gh binary.
        # Public repository reads work without a token; a token is needed for
        # private repositories and publishing reviews.
        return _run_github_rest(args, input)
    except subprocess.TimeoutExpired as exc:
        raise GitHubError("GitHub CLI timed out") from exc
    except OSError as exc:
        raise GitHubError(f"GitHub CLI failed: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "gh command failed").strip()
        raise GitHubError(detail)
    return result.stdout


def _run_github_rest(args: list[str], input: str | None = None) -> str:
    """Small gh-compatible REST fallback for serverless deployments."""
    token = os.environ.get("GITHUB_TOKEN", "").strip() or os.environ.get("GH_TOKEN", "").strip()
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        if args and args[0] == "api":
            method = "GET"
            if "--method" in args:
                method = args[args.index("--method") + 1].upper()
            api_args = list(args[1:])
            for option in ("--method", "--input"):
                if option in api_args:
                    index = api_args.index(option)
                    del api_args[index:index + 2]
            endpoint = next((item for item in api_args if not item.startswith("-")), "")
            if not endpoint:
                raise GitHubError("GitHub API endpoint is missing")
            url = f"https://api.github.com/{endpoint.lstrip('/')}"
            response = httpx.request(method, url, headers=headers, content=input, timeout=45)
            if response.status_code >= 400:
                detail = response.json().get("message", response.text) if response.text else "GitHub API request failed"
                raise GitHubError(str(detail))
            return response.text

        if len(args) >= 2 and args[0:2] == ["pr", "view"]:
            number = args[2]
            repo = args[args.index("--repo") + 1]
            response = httpx.get(f"https://api.github.com/repos/{repo}/pulls/{number}", headers=headers, timeout=45)
            if response.status_code >= 400:
                raise GitHubError(response.json().get("message", "GitHub pull request lookup failed"))
            item = response.json()
            return json.dumps({
                "number": item.get("number"),
                "url": item.get("html_url"),
                "headRefOid": (item.get("head") or {}).get("sha"),
                "headRefName": (item.get("head") or {}).get("ref"),
                "title": item.get("title"),
            })

        if len(args) >= 2 and args[0:2] == ["pr", "diff"]:
            number = args[2]
            repo = args[args.index("--repo") + 1]
            diff_headers = {**headers, "Accept": "application/vnd.github.v3.diff"}
            response = httpx.get(f"https://api.github.com/repos/{repo}/pulls/{number}", headers=diff_headers, timeout=45)
            if response.status_code >= 400:
                raise GitHubError(response.json().get("message", "GitHub pull request diff failed"))
            return response.text
    except httpx.RequestError as exc:
        raise GitHubError(f"GitHub API request failed: {exc}") from exc

    raise GitHubError("GitHub CLI is unavailable and this command has no REST fallback")
