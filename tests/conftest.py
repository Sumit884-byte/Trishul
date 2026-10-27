import os
import subprocess
from pathlib import Path

import pytest

from apps.api.trishul import config, meterless


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch):
    monkeypatch.setattr(config, "_ENV_LOADED", True)
    for key in (
        "TRISHUL_API_TOKEN",
        "TRISHUL_LLM_PROVIDER",
        "TRISHUL_GITHUB_REPO",
        "TRISHUL_MAX_CONTEXT_FILES",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_MODEL",
        "ZETARIS_REST_URL",
        "ZETARIS_ORG_ID",
        "ZETARIS_API_KEY",
        "ZETARIS_USERNAME",
        "ZETARIS_PASSWORD",
        "ZETARIS_EVIDENCE_LIMIT",
        "TRISHUL_HISTORY_DSN",
        "METERLESS_BASE_URL",
        "METERLESS_TOKEN",
        "METERLESS_TOKEN_FILE",
        "METERLESS_MODE",
        "METERLESS_MODEL",
        "METERLESS_APP",
        "METERLESS_SCOPE",
        "METERLESS_TIMEOUT",
        "TRISHUL_WORKSPACE",
        "VERCEL",
    ):
        monkeypatch.delenv(key, raising=False)
    meterless.set_session_token(None)
    monkeypatch.setattr(meterless, "_detected_url", None)
    # Never read a real runtime token from this machine during tests.
    monkeypatch.setattr(meterless, "STATE_DIRS", ())


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=env)


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "--template=")
    return path
