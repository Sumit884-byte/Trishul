from __future__ import annotations

from pathlib import Path
import importlib.util
import shutil
import subprocess
import time

from .schemas import CommandResult, VerificationResult


class ProjectVerifier:
    def __init__(self, root: Path, timeout: int = 60, focus_file: str | None = None):
        self.root = root
        self.timeout = timeout
        self.focus_file = focus_file

    def detect(self) -> list[tuple[str, str, list[str]]]:
        commands: list[tuple[str, str, list[str]]] = []
        if (self.root / "pyproject.toml").exists() or (self.root / "pytest.ini").exists() or (self.root / "tests").exists():
            if importlib.util.find_spec("pytest"):
                test_target = self._focused_test()
                command = ["python", "-m", "pytest", "-q", test_target] if test_target else ["python", "-m", "pytest", "-q"]
                commands.append(("tests", " ".join(command), command))
            else:
                commands.append(("tests", "pytest unavailable", []))
            if shutil.which("ruff") and (self.root / "pyproject.toml").exists():
                commands.append(("lint", "ruff check .", ["ruff", "check", "."]))
            if shutil.which("mypy") and (self.root / "pyproject.toml").exists():
                commands.append(("typecheck", "mypy .", ["mypy", "."]))
        package = self.root / "package.json"
        if package.exists():
            import json
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
            manager = "yarn" if (self.root / "yarn.lock").exists() else "pnpm" if (self.root / "pnpm-lock.yaml").exists() else "npm"
            for category, script in (("tests", "test"), ("lint", "lint"), ("typecheck", "typecheck")):
                if script in scripts and shutil.which(manager):
                    commands.append((category, f"{manager} run {script}", [manager, "run", script]))
        return commands

    def _focused_test(self) -> str | None:
        if not self.focus_file:
            return None
        stem = Path(self.focus_file).stem
        tests_dir = self.root / "tests"
        candidates = sorted(tests_dir.glob(f"test_{stem}*.py")) if tests_dir.is_dir() else []
        return candidates[0].relative_to(self.root).as_posix() if candidates else None

    def run(self) -> VerificationResult:
        started = time.monotonic()
        results: list[CommandResult] = []
        for category, display, command in self.detect():
            if not command:
                results.append(CommandResult(command=display, category=category, status="unavailable"))
                continue
            moment = time.monotonic()
            try:
                result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, timeout=self.timeout)
                status = "passed" if result.returncode == 0 else "failed"
                output = (result.stdout + "\n" + result.stderr).strip()[-12000:]
                results.append(CommandResult(command=display, category=category, status=status, exit_code=result.returncode, duration=time.monotonic() - moment, output=output))
            except subprocess.TimeoutExpired as exc:
                results.append(CommandResult(command=display, category=category, status="timed_out", duration=time.monotonic() - moment, output=str(exc)))
        passed = [r.command for r in results if r.status == "passed"]
        failed = [r.command for r in results if r.status in {"failed", "timed_out"}]
        skipped = [r.command for r in results if r.status in {"skipped", "unavailable"}]
        status = "failed" if failed else "passed" if passed else "not_run"
        return VerificationResult(status=status, commands_run=results, passed=passed, failed=failed, skipped=skipped, duration=time.monotonic() - started)
