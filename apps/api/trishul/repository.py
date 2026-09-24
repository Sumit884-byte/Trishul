from pathlib import Path
import subprocess

from .schemas import RepositorySummary


_SKIP = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "dist"}
_LANGUAGES = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".rb": "Ruby",
    ".php": "PHP",
    ".md": "Markdown",
}
_CONFIG_NAMES = {"pyproject.toml", "package.json", "requirements.txt", ".eslintrc", "tsconfig.json"}
_MAX_WALK = 5000


def _git(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        result = subprocess.run(args, cwd=repo, capture_output=True, text=True, timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode:
        return None
    return result


def _tracked_files(repo: Path) -> list[str] | None:
    root = _git(repo, ["git", "rev-parse", "--show-toplevel"])
    if root is None:
        return None
    toplevel = Path(root.stdout.strip()).resolve()
    pathspec = "." if repo == toplevel else repo.relative_to(toplevel).as_posix()
    names: list[str] = []
    for args in (
        ["git", "ls-files", "-z", "--", pathspec],
        ["git", "ls-files", "--others", "--exclude-standard", "-z", "--", pathspec],
    ):
        listed = _git(toplevel, args)
        if listed is None:
            return None
        names.extend(item for item in listed.stdout.split("\0") if item and Path(item).name != ".env")
    return list(dict.fromkeys(names))


def _is_test(path: str) -> bool:
    name = Path(path).name
    return (
        name.startswith("test_")
        or name.endswith(("_test.py", ".test.js", ".test.ts", ".test.tsx", ".spec.js", ".spec.ts", ".spec.tsx"))
        or "/tests/" in f"/{path}"
        or path.startswith("tests/")
    )


class RepositoryAnalyzer:
    def analyze(self, repository_path: str | None) -> RepositorySummary:
        repo = Path(repository_path or ".").resolve()
        tracked = _tracked_files(repo)
        files = tracked if tracked is not None else _walk(repo)
        branch_result = _git(repo, ["git", "branch", "--show-current"])
        commit_result = _git(repo, ["git", "rev-parse", "--short", "HEAD"])
        branch = branch_result.stdout.strip() if branch_result and branch_result.stdout.strip() else "working-tree"
        commit = commit_result.stdout.strip() if commit_result and commit_result.stdout.strip() else None
        languages = sorted({_LANGUAGES[suffix] for path in files if (suffix := Path(path).suffix.lower()) in _LANGUAGES})
        names = {Path(path).name for path in files}
        frameworks = []
        if "requirements.txt" in names or "pyproject.toml" in names:
            frameworks.append("Python")
        if "package.json" in names:
            frameworks.append("Node.js")
        tests = [path for path in files if _is_test(path)]
        configs = [
            path
            for path in files
            if Path(path).name in _CONFIG_NAMES or (Path(path).name.startswith(".env") and Path(path).name != ".env")
        ]
        ordered = sorted(files)
        return RepositorySummary(
            name=repo.name,
            branch=branch,
            commit=commit,
            languages=languages,
            frameworks=frameworks,
            files=ordered,
            test_files=sorted(tests),
            config_files=sorted(configs),
            file_count=len(ordered),
        )


def _walk(repo: Path) -> list[str]:
    files: list[str] = []
    if not repo.exists():
        return files
    for path in repo.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(repo)
        if _SKIP.intersection(relative.parts) or path.name == ".env":
            continue
        files.append(relative.as_posix())
        if len(files) >= _MAX_WALK:
            break
    return files


def public_repository(summary: RepositorySummary, limit: int) -> RepositorySummary:
    return summary.model_copy(
        update={
            "files": summary.files[:limit],
            "test_files": summary.test_files[:limit],
            "config_files": summary.config_files[:limit],
            "file_count": summary.file_count,
            "files_truncated": summary.file_count > limit,
        }
    )
