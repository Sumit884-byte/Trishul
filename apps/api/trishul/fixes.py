from __future__ import annotations

from pathlib import Path
import difflib
import re
import shutil
import subprocess
import tempfile

from .schemas import Finding, FixResponse


def prepare_fix(repository: Path, finding: Finding) -> FixResponse:
    """Apply a one-line suggestion only inside a temporary copy."""
    if not finding.suggestion:
        return FixResponse(status="failed", file=finding.file, line=finding.line, error="This finding has no safe, generated patch.")
    if finding.confidence < 0.8:
        return FixResponse(status="failed", file=finding.file, line=finding.line, error="Only high-confidence findings can be auto-fixed.")

    source = _safe_file(repository, finding.file)
    if source is None:
        return FixResponse(status="failed", file=finding.file, line=finding.line, error="Finding points outside the repository or to a missing file.")
    try:
        original = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return FixResponse(status="failed", file=finding.file, line=finding.line, error=f"Cannot read target file: {exc}")

    lines = original.splitlines(keepends=True)
    index = finding.line - 1
    if index < 0 or index >= len(lines):
        return FixResponse(status="failed", file=finding.file, line=finding.line, error="The referenced line no longer exists.")
    expected = _evidence_text(finding.evidence)
    if expected is not None and lines[index].rstrip("\r\n").strip() != expected.strip():
        return FixResponse(status="failed", file=finding.file, line=finding.line, error="The source line changed since the review; refusing to apply a stale fix.")

    with tempfile.TemporaryDirectory(prefix="trishul-fix-") as workspace:
        isolated = Path(workspace) / "repository"
        shutil.copytree(repository, isolated, ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "__pycache__"))
        target = isolated / finding.file
        replacement = finding.suggestion
        newline = "\r\n" if lines[index].endswith("\r\n") else "\n"
        target_lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
        target_lines[index] = replacement.rstrip("\r\n") + newline
        target.write_text("".join(target_lines), encoding="utf-8")
        verification = _verify(target)
        updated = target.read_text(encoding="utf-8").splitlines(keepends=True)
        diff = "".join(difflib.unified_diff(lines, updated, fromfile=f"a/{finding.file}", tofile=f"b/{finding.file}"))
    failed = [item for item in verification if item.startswith("FAIL")]
    return FixResponse(status="failed" if failed else "verified", file=finding.file, line=finding.line, diff=diff, verification=verification, error="Fix verification failed." if failed else None)


def _safe_file(repository: Path, relative: str) -> Path | None:
    candidate = (repository / relative).resolve()
    root = repository.resolve()
    if candidate != root and root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def _evidence_text(evidence: str) -> str | None:
    match = re.match(r"^Added line \d+: (.*)$", evidence, flags=re.DOTALL)
    return match.group(1) if match else None


def _verify(target: Path) -> list[str]:
    if target.suffix == ".py":
        result = subprocess.run(["python", "-m", "py_compile", str(target)], capture_output=True, text=True, timeout=15)
        if result.returncode:
            return [f"FAIL Python syntax check: {(result.stderr or result.stdout).strip()}"]
        return ["PASS Python syntax check"]
    return ["PASS isolated patch applied", "SKIP language-specific checks are not configured"]
