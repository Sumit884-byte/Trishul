"""Meterless runtime: an OpenAI-compatible model endpoint on this machine.

Follows the Meterless Runtime 0.90.0 provider contract. Everything is set
from the environment or .env:

    TRISHUL_LLM_PROVIDER=meterless
    METERLESS_BASE_URL=http://127.0.0.1:8088   # unset: Auto Detect
    METERLESS_TOKEN=...                        # or METERLESS_TOKEN_FILE; unset: <stateDir>/proxy-token
    METERLESS_MODE=auto                        # or nemotron
    METERLESS_MODEL=                           # pin one id from /v1/models

Model ids are routing modes such as `meterless/auto`. `GET /healthz` only shows
the process is up. `GET /v1/models` decides: 401 or 403 is unauthorized, 200
with `meterless/*` ids is online, and anything else is offline.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from .config import ConfigError, Settings, get_settings, load_env
from .providers import OpenAIReviewAgent
from .schemas import MeterlessStatus


DEFAULT_BASE_URL = "http://127.0.0.1:8088/v1"
AUTO_MODEL = "meterless/auto"
PLACEHOLDER_TOKEN = "rt-local"
DETECT_PORTS = (8088, 8090, 8787, 11434)
DETECT_HOSTS = ("127.0.0.1", "localhost", "[::1]")
# Where the runtime writes its token on each edition (<stateDir>/proxy-token).
STATE_DIRS = (
    "~/Library/Application Support/ai.meterless.runtime",
    "%LOCALAPPDATA%/ai.meterless.runtime",
    "/var/lib/meterless",
)
TIMEOUT = 180.0
ModelMode = Literal["auto", "nemotron"]
_V1_SUFFIX = re.compile(r"(?:/v1)+$", re.IGNORECASE)

# A token entered on the review page. It lasts until the API restarts and is
# never written to disk.
_session_token: str | None = None
# The first base URL Auto Detect found, kept for the life of the process.
_detected_url: str | None = None


def normalize_base_url(value: str | None) -> str:
    """Return host/v1 for any pasted URL, never host/v1/v1."""
    text = (value or "").strip()
    if not text:
        return DEFAULT_BASE_URL
    if "://" not in text:
        text = f"http://{text}"
    text = text.rstrip("/")
    for suffix in ("/chat/completions", "/models", "/healthz"):
        if text.lower().endswith(suffix):
            text = text[: -len(suffix)].rstrip("/")
    return _V1_SUFFIX.sub("", text) + "/v1"


def host_url(base_url: str) -> str:
    return _V1_SUFFIX.sub("", base_url.rstrip("/"))


@dataclass(frozen=True)
class MeterlessSettings:
    base_url: str
    auto_detect: bool
    token: str | None
    token_source: str
    app: str
    scope: str
    mode: ModelMode
    model: str | None
    timeout: float


def _read_token_file(path: str) -> str | None:
    try:
        return Path(path).expanduser().read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def default_token_file() -> Path | None:
    for folder in STATE_DIRS:
        path = Path(os.path.expandvars(folder)).expanduser() / "proxy-token"
        if path.is_file():
            return path
    return None


def meterless_settings() -> MeterlessSettings:
    load_env()
    token, source = None, "none"
    if _session_token:
        token, source = _session_token, "page"
    elif os.environ.get("METERLESS_TOKEN", "").strip():
        token, source = os.environ["METERLESS_TOKEN"].strip(), "env"
    elif os.environ.get("METERLESS_TOKEN_FILE", "").strip():
        token = _read_token_file(os.environ["METERLESS_TOKEN_FILE"].strip())
        source = "file" if token else "none"
    elif (state_token := default_token_file()) is not None:
        token = _read_token_file(str(state_token))
        source = "runtime" if token else "none"
    mode = os.environ.get("METERLESS_MODE", "auto").strip().lower()
    try:
        timeout = float(os.environ.get("METERLESS_TIMEOUT", TIMEOUT))
    except ValueError:
        timeout = TIMEOUT
    pasted = os.environ.get("METERLESS_BASE_URL", "").strip()
    auto_detect = not pasted or pasted.lower() == "auto"
    return MeterlessSettings(
        base_url=(_detected_url or DEFAULT_BASE_URL) if auto_detect else normalize_base_url(pasted),
        auto_detect=auto_detect,
        token=token,
        token_source=source,
        app=os.environ.get("METERLESS_APP", "trishul").strip() or "trishul",
        scope=os.environ.get("METERLESS_SCOPE", "user").strip() or "user",
        mode="nemotron" if mode == "nemotron" else "auto",
        model=os.environ.get("METERLESS_MODEL", "").strip() or None,
        timeout=timeout if timeout > 0 else TIMEOUT,
    )


def set_session_token(token: str | None) -> None:
    global _session_token
    _session_token = (token or "").strip() or None


def token_problem(token: str | None) -> str | None:
    if not token:
        return "No Meterless token. Start the runtime so it writes proxy-token, set METERLESS_TOKEN or METERLESS_TOKEN_FILE, or enter one on the review page."
    if token == PLACEHOLDER_TOKEN:
        return f"'{PLACEHOLDER_TOKEN}' is the placeholder token. Use the runtime's proxy token."
    return None


def headers(settings: MeterlessSettings, chat: bool = False) -> dict[str, str]:
    sent = {"Authorization": f"Bearer {settings.token}", "meterless-app": settings.app}
    if chat:
        sent["meterless-scope"] = settings.scope
    return sent


def choose_model(models: list[str], mode: ModelMode, pinned: str | None) -> str:
    if pinned:
        if models and pinned not in models:
            raise ConfigError(f"METERLESS_MODEL '{pinned}' is not served by the runtime: {', '.join(models)}")
        return pinned
    if not models:
        raise ConfigError("The Meterless runtime reports no models")
    if mode == "nemotron":
        nemotron = [item for item in models if "nemotron" in item.lower()]
        if not nemotron:
            raise ConfigError(f"Nemotron mode is on but the runtime serves no Nemotron route: {', '.join(models)}")
        return nemotron[0]
    if AUTO_MODEL in models:
        return AUTO_MODEL
    routing = [item for item in models if item.startswith("meterless/")]
    return (routing or models)[0]


class MeterlessRuntime:
    def __init__(self, settings: MeterlessSettings | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings or meterless_settings()
        self.transport = transport

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, transport=self.transport)

    async def process_up(self, base_url: str | None = None) -> bool:
        try:
            async with self._client(5) as client:
                response = await client.get(f"{host_url(base_url or self.settings.base_url)}/healthz")
        except httpx.HTTPError:
            return False
        return response.status_code < 500

    async def _probe(self, base_url: str) -> tuple[str, str | None, list[str]]:
        """Return (state, detail, models) for one base URL."""
        try:
            async with self._client(10) as client:
                response = await client.get(f"{base_url}/models", headers=headers(self.settings))
        except httpx.HTTPError as exc:
            return "offline", f"Cannot reach {base_url}: {exc}", []
        if response.status_code in (401, 403):
            return "unauthorized", f"The runtime rejected the token ({response.status_code})", []
        if response.status_code != 200:
            return "offline", f"GET /v1/models returned HTTP {response.status_code}", []
        try:
            models = [str(item["id"]) for item in response.json().get("data", []) if isinstance(item, dict) and item.get("id")]
        except (ValueError, AttributeError):
            return "offline", "GET /v1/models did not return a model list", []
        if not any(item.startswith("meterless/") for item in models):
            return "offline", "GET /v1/models listed no meterless/* routing modes", models
        return "online", None, models

    async def detect(self) -> str | None:
        """Auto Detect: the first online or unauthorized runtime on the known ports."""
        global _detected_url
        candidates = [f"http://{host}:{port}/v1" for port in DETECT_PORTS for host in DETECT_HOSTS]
        if _detected_url:
            candidates.insert(0, _detected_url)
        for candidate in candidates:
            state, _detail, _models = await self._probe(candidate)
            if state in ("online", "unauthorized"):
                _detected_url = candidate
                return candidate
        return None

    async def status(self, mode: ModelMode | None = None) -> MeterlessStatus:
        settings = self.settings
        mode = mode or settings.mode
        base_url = settings.base_url
        problem = token_problem(settings.token)
        if settings.auto_detect and not problem:
            base_url = await self.detect() or base_url
        active = get_settings().llm_provider == "meterless"
        base = {"base_url": base_url, "mode": mode, "token_source": settings.token_source, "active": active}
        if problem:
            return MeterlessStatus(state="unauthorized", detail=problem, process_up=await self.process_up(base_url), **base)
        state, detail, models = await self._probe(base_url)
        if state != "online":
            up = state == "unauthorized" or await self.process_up(base_url)
            return MeterlessStatus(state=state, detail=detail, process_up=up, models=models, **base)
        try:
            model = choose_model(models, mode, settings.model)
        except ConfigError as exc:
            return MeterlessStatus(state="online", detail=str(exc), process_up=True, models=models, **base)
        return MeterlessStatus(state="online", process_up=True, models=models, model=model, **base)


class MeterlessReviewAgent(OpenAIReviewAgent):
    name = "Meterless Review"

    def __init__(self, settings: Settings, runtime: MeterlessRuntime | None = None, mode: ModelMode | None = None, client: httpx.AsyncClient | None = None):
        super().__init__(settings, client)
        self.runtime = runtime or MeterlessRuntime()
        self.mode = mode
        self.model_id: str | None = None
        self.used_mode: ModelMode | None = None

    async def target(self) -> tuple[str, dict[str, str], str, float]:
        status = await self.runtime.status(self.mode)
        if status.state != "online":
            raise ConfigError(f"Meterless is {status.state}: {status.detail}")
        if not status.model:
            raise ConfigError(status.detail or "Meterless did not choose a model")
        self.model_id, self.used_mode = status.model, status.mode
        runtime = self.runtime.settings
        return f"{status.base_url}/chat/completions", headers(runtime, chat=True), status.model, runtime.timeout

