from pathlib import Path
import re
import subprocess

from .schemas import ChangeSummary, ChangedFile


class DiffParser:
    def parse(self, repository_path: str | None, source: str = "working", commit_range: str | None = None) -> ChangeSummary:
        repo = Path(repository_path or ".").resolve()
        args = ["git", "diff", "--no-ext-diff", "--unified=3", "--no-color"]
        label = source
        if source == "staged":
            args.append("--cached")
        elif source == "committed":
            args.append(commit_range or "HEAD~1..HEAD")
            label = commit_range or "HEAD~1..HEAD"
        result = subprocess.run(args, cwd=repo, capture_output=True, text=True, timeout=15)
        patch = result.stdout if result.returncode == 0 else ""
        files: list[ChangedFile] = []
        current: ChangedFile | None = None
        for line in patch.splitlines():
            match = re.match(r"^diff --git a/(.+) b/(.+)$", line)
            if match:
                current = ChangedFile(path=match.group(2), status="modified")
                files.append(current)
            elif current and line.startswith("+") and not line.startswith("+++"):
                current.additions += 1
            elif current and line.startswith("-") and not line.startswith("---"):
                current.deletions += 1
        return ChangeSummary(source=label, files=files, additions=sum(f.additions for f in files), deletions=sum(f.deletions for f in files), patch=patch)
