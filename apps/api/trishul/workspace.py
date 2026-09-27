from __future__ import annotations

from pathlib import Path
import os
import shutil
import subprocess
import tempfile


class FixWorkspace:
    def __init__(self, source: Path, session_id: str):
        self.source = source.resolve()
        self.path = Path(tempfile.mkdtemp(prefix=f"trishul-{session_id}-")).resolve() / "repo"
        shutil.copytree(self.source, self.path, ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "__pycache__", ".trishul"))
        self._init_git()

    def _init_git(self) -> None:
        subprocess.run(["git", "init", "--quiet"], cwd=self.path, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=self.path, check=True, capture_output=True)
        env = os.environ.copy()
        env.update({"GIT_AUTHOR_NAME": "Trishul", "GIT_AUTHOR_EMAIL": "trishul@localhost", "GIT_COMMITTER_NAME": "Trishul", "GIT_COMMITTER_EMAIL": "trishul@localhost"})
        subprocess.run(["git", "commit", "--quiet", "-m", "workspace baseline"], cwd=self.path, check=True, capture_output=True, env=env)

    def cleanup(self) -> None:
        shutil.rmtree(self.path.parent, ignore_errors=True)

    def apply_line(self, file: str, line: int, replacement: str) -> str:
        target = (self.path / file).resolve()
        if self.path not in target.parents or not target.is_file():
            raise ValueError("Target file is outside the isolated workspace")
        lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
        if not 0 < line <= len(lines):
            raise ValueError("Target line does not exist")
        newline = "\r\n" if lines[line - 1].endswith("\r\n") else "\n"
        lines[line - 1] = replacement.rstrip("\r\n") + newline
        target.write_text("".join(lines), encoding="utf-8")
        result = subprocess.run(["git", "diff", "--no-color"], cwd=self.path, capture_output=True, text=True, check=True)
        return result.stdout

    def reset_to_baseline(self) -> None:
        subprocess.run(["git", "restore", "."], cwd=self.path, capture_output=True, text=True, check=True)

    def diff(self) -> str:
        result = subprocess.run(["git", "diff", "--no-color"], cwd=self.path, capture_output=True, text=True, check=True)
        return result.stdout
