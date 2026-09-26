from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv


class ConfigError(Exception):
    pass


_ENV_LOADED = False


def load_env() -> None:
    global _ENV_LOADED
    if not _ENV_LOADED:
        load_dotenv(override=False)
        _ENV_LOADED = True


@dataclass(frozen=True)
class Settings:
    repository: Path
    allowed_root: Path
    max_context_files: int
    llm_provider: str
    cors_origins: list[str]
    api_token: str | None
    openai_api_key: str | None
    openai_base_url: str
    openai_model: str
    github_repo: str | None


def _resolve_dir(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def get_settings() -> Settings:
    load_env()
    repository = _resolve_dir(os.environ.get("TRISHUL_REPOSITORY", "."))
    allowed = os.environ.get("TRISHUL_ALLOWED_ROOT", "").strip()
    allowed_root = _resolve_dir(allowed) if allowed else repository
    try:
        limit = int(os.environ.get("TRISHUL_MAX_CONTEXT_FILES", "12"))
    except ValueError:
        limit = 12
    origins = [
        item.strip()
        for item in os.environ.get(
            "TRISHUL_CORS_ORIGINS",
            "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5173,http://localhost:5173",
        ).split(",")
        if item.strip()
    ]
    return Settings(
        repository=repository,
        allowed_root=allowed_root,
        max_context_files=max(1, limit),
        llm_provider=os.environ.get("TRISHUL_LLM_PROVIDER", "mock").strip().lower() or "mock",
        cors_origins=origins or ["http://127.0.0.1:8000"],
        api_token=os.environ.get("TRISHUL_API_TOKEN", "").strip() or None,
        openai_api_key=os.environ.get("OPENAI_API_KEY", "").strip() or None,
        openai_base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
        openai_model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
        github_repo=os.environ.get("TRISHUL_GITHUB_REPO", "").strip() or None,
    )


def resolve_repository(requested: str | None, settings: Settings) -> Path:
    if requested and requested.strip():
        target = _resolve_dir(requested.strip())
    else:
        target = settings.repository
    root = settings.allowed_root
    if target != root and root not in target.parents:
        raise ConfigError("Repository path is outside the allowed root")
    if not target.exists() or not target.is_dir():
        raise ConfigError("Repository path is not a directory")
    return target
