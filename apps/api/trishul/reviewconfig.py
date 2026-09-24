from dataclasses import dataclass, field
from pathlib import Path
import fnmatch
import subprocess

from .diff import without_paths
from .schemas import ChangeSummary


DEFAULT_IGNORES = (
    "dist/**",
    "build/**",
    "vendor/**",
    "node_modules/**",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "*.min.js",
    "*.min.css",
)
_PROFILES = {"chill", "balanced", "assertive"}


@dataclass(frozen=True)
class ReviewConfig:
    profile: str = "balanced"
    ignore: tuple[str, ...] = field(default_factory=lambda: DEFAULT_IGNORES)


def load_review_config(repository: Path) -> ReviewConfig:
    config = ReviewConfig()
    for root in _config_roots(repository):
        path = root / ".trishul.yml"
        if path.is_file():
            config = _merge(config, _parse(path.read_text(encoding="utf-8")))
    return config


def apply_ignores(change: ChangeSummary, patterns: tuple[str, ...]) -> tuple[ChangeSummary, list[str]]:
    ignored = [item.path for item in change.files if _matches(item.path, patterns)]
    if not ignored:
        return change, []
    skipped = set(ignored)
    files = [item for item in change.files if item.path not in skipped]
    return (
        change.model_copy(
            update={
                "files": files,
                "patch": without_paths(change.patch, skipped),
                "additions": sum(item.additions for item in files),
                "deletions": sum(item.deletions for item in files),
            }
        ),
        ignored,
    )


def _config_roots(repository: Path) -> list[Path]:
    roots = []
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=repository,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (subprocess.TimeoutExpired, OSError):
        result = None
    if result and result.returncode == 0 and result.stdout.strip():
        roots.append(Path(result.stdout.strip()).resolve())
    if repository.resolve() not in roots:
        roots.append(repository.resolve())
    return roots


def _parse(text: str) -> dict:
    profile = None
    ignores: list[str] = []
    in_ignore = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if in_ignore and (line[:1].isspace() or stripped.startswith("- ")):
            item = stripped[2:].strip() if stripped.startswith("- ") else stripped
            item = item.strip("\"'")
            if item:
                ignores.append(item)
            continue
        in_ignore = False
        key, separator, value = stripped.partition(":")
        if not separator:
            continue
        if key.strip() == "profile" and value.strip():
            profile = value.strip().strip("\"'")
        elif key.strip() == "ignore":
            in_ignore = True
    return {"profile": profile, "ignore": ignores}


def _merge(config: ReviewConfig, parsed: dict) -> ReviewConfig:
    profile = parsed.get("profile")
    extra = tuple(parsed.get("ignore") or [])
    return ReviewConfig(
        profile=profile if profile in _PROFILES else config.profile,
        ignore=tuple(dict.fromkeys((*config.ignore, *extra))),
    )


def _matches(path: str, patterns: tuple[str, ...]) -> bool:
    name = Path(path).name
    for pattern in patterns:
        if pattern.endswith("/**"):
            prefix = pattern[:-3].rstrip("/")
            if path == prefix or path.startswith(prefix + "/"):
                return True
        elif fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(name, pattern):
            return True
    return False
