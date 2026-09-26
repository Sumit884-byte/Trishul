from dataclasses import dataclass, field
from pathlib import Path
import fnmatch
import subprocess

import yaml

from .config import ConfigError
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
    block_merge_on: tuple[str, ...] = ()
    critical_paths: tuple[str, ...] = ()
    large_change: int = 300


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
    try:
        loaded = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Could not read .trishul.yml: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ConfigError(".trishul.yml must be a mapping")
    profile = loaded.get("profile")
    return {
        "profile": profile.strip() if isinstance(profile, str) else None,
        "ignore": _string_list(loaded, "ignore"),
        "block_merge_on": _string_list(loaded, "block_merge_on"),
        "critical_paths": _string_list(loaded, "critical_paths"),
        "large_change": _positive_int(loaded, "large_change"),
    }


def _string_list(loaded: dict, key: str) -> list[str]:
    value = loaded.get(key)
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return [item for item in value if item]
    raise ConfigError(f".trishul.yml {key} must be a list of strings")


def _positive_int(loaded: dict, key: str) -> int | None:
    if key not in loaded or loaded[key] is None:
        return None
    value = loaded[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(f".trishul.yml {key} must be a positive integer")
    return value


def _merge(config: ReviewConfig, parsed: dict) -> ReviewConfig:
    profile = parsed.get("profile")
    extra = tuple(parsed.get("ignore") or [])
    return ReviewConfig(
        profile=profile if profile in _PROFILES else config.profile,
        ignore=tuple(dict.fromkeys((*config.ignore, *extra))),
        block_merge_on=tuple(dict.fromkeys((*config.block_merge_on, *(parsed.get("block_merge_on") or [])))),
        critical_paths=tuple(dict.fromkeys((*config.critical_paths, *(parsed.get("critical_paths") or [])))),
        large_change=parsed["large_change"] or config.large_change,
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
