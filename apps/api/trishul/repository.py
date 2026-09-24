from pathlib import Path
import subprocess

from .schemas import RepositorySummary


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=10)
    if result.returncode:
        return ""
    return result.stdout.strip()


class RepositoryAnalyzer:
    def analyze(self, repository_path: str | None) -> RepositorySummary:
        repo = Path(repository_path or ".").resolve()
        tracked = _git(repo, "ls-files")
        files = tracked.splitlines() if tracked else [p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts]
        branch = _git(repo, "branch", "--show-current") or "working-tree"
        commit = _git(repo, "rev-parse", "--short", "HEAD") or None
        languages: set[str] = set()
        for path in files:
            suffix = Path(path).suffix.lower()
            languages.update({"Python"} if suffix == ".py" else {"TypeScript"} if suffix in {".ts", ".tsx"} else {"JavaScript"} if suffix in {".js", ".jsx"} else {"Markdown"} if suffix == ".md" else set())
        names = {Path(p).name for p in files}
        frameworks = []
        if "requirements.txt" in names or "pyproject.toml" in names:
            frameworks.append("Python")
        if "package.json" in names:
            frameworks.append("Node.js")
        tests = [p for p in files if Path(p).name.startswith("test_") or "/tests/" in f"/{p}" or p.startswith("tests/")]
        configs = [p for p in files if Path(p).name in {"pyproject.toml", "package.json", "requirements.txt", ".eslintrc", "tsconfig.json"} or Path(p).name.startswith(".env")]
        return RepositorySummary(name=repo.name, branch=branch, commit=commit, languages=sorted(languages), frameworks=frameworks, files=sorted(files), test_files=sorted(tests), config_files=sorted(configs))
