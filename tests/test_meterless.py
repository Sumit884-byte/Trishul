import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.api.trishul.config import ConfigError, get_settings
from apps.api.trishul.factory import build_agents
from apps.api.trishul.main import app
from apps.api.trishul.meterless import (
    MeterlessReviewAgent,
    MeterlessRuntime,
    choose_model,
    meterless_settings,
    normalize_base_url,
)
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.schemas import ChangeSummary, RepositorySummary
from tests.conftest import git, init_repo

MODELS = ["meterless/fast", "meterless/auto", "meterless/text", "nvidia/nemotron-nano-9b-v2"]


class Runtime:
    """Answers like a Meterless runtime and records every request."""

    def __init__(self, status=200, models=MODELS, up=True):
        self.status, self.models, self.up = status, models, up
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.up:
            raise httpx.ConnectError("refused", request=request)
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/v1/models":
            if self.status != 200:
                return httpx.Response(self.status, json={"error": "nope"})
            return httpx.Response(200, json={"data": [{"id": item} for item in self.models]})
        if request.url.path == "/v1/chat/completions":
            content = '[{"severity":"medium","category":"bug","file":"app.py","line":1,"title":"Model finding","description":"d","evidence":"e","confidence":0.6}]'
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        return httpx.Response(404)

    def transport(self):
        return httpx.MockTransport(self.handler)


def _runtime(fake, monkeypatch, **env):
    monkeypatch.setenv("METERLESS_TOKEN", env.pop("token", "proxy-123"))
    monkeypatch.setenv("METERLESS_BASE_URL", env.pop("base_url", "http://127.0.0.1:8088"))
    for key, value in env.items():
        monkeypatch.setenv(f"METERLESS_{key.upper()}", value)
    return MeterlessRuntime(meterless_settings(), fake.transport())


@pytest.mark.parametrize(
    "pasted",
    ["127.0.0.1:8088", "http://127.0.0.1:8088/", "http://127.0.0.1:8088/v1", "http://127.0.0.1:8088/v1/v1", "http://127.0.0.1:8088/v1/models"],
)
def test_any_pasted_url_becomes_host_v1(pasted):
    assert normalize_base_url(pasted) == "http://127.0.0.1:8088/v1"


def test_settings_come_from_env_with_plan_defaults(monkeypatch, tmp_path):
    settings = meterless_settings()
    assert settings.base_url == "http://127.0.0.1:8088/v1" and settings.auto_detect
    assert (settings.app, settings.scope, settings.timeout, settings.mode) == ("trishul", "user", 180, "auto")
    token = tmp_path / "proxy-token"
    token.write_text("from-file\n")
    monkeypatch.setenv("METERLESS_TOKEN_FILE", str(token))
    monkeypatch.setenv("METERLESS_MODE", "nemotron")
    settings = meterless_settings()
    assert (settings.token, settings.token_source, settings.mode) == ("from-file", "file", "nemotron")


def test_placeholder_token_is_rejected_before_any_model_call(monkeypatch):
    fake = Runtime()
    status = asyncio.run(_runtime(fake, monkeypatch, token="rt-local").status())
    assert status.state == "unauthorized"
    assert "placeholder" in status.detail
    assert all(item.url.path != "/v1/models" for item in fake.requests)


def test_models_decides_online_and_sends_the_meterless_headers(monkeypatch):
    fake = Runtime()
    status = asyncio.run(_runtime(fake, monkeypatch).status())
    assert status.state == "online" and status.model == "meterless/auto"
    request = next(item for item in fake.requests if item.url.path == "/v1/models")
    assert request.headers["Authorization"] == "Bearer proxy-123"
    assert request.headers["meterless-app"] == "trishul"
    # meterless-scope belongs on chat requests only.
    assert "meterless-scope" not in request.headers


def test_models_without_meterless_routing_ids_is_offline(monkeypatch):
    status = asyncio.run(_runtime(Runtime(models=["llama3"]), monkeypatch).status())
    assert status.state == "offline" and "meterless/*" in status.detail


def test_auto_detect_finds_the_runtime_on_a_later_port(monkeypatch):
    fake = Runtime()
    handler = fake.handler

    def only_8787(request):
        if request.url.port != 8787:
            raise httpx.ConnectError("refused", request=request)
        return handler(request)

    monkeypatch.setenv("METERLESS_TOKEN", "proxy-123")
    runtime = MeterlessRuntime(meterless_settings(), httpx.MockTransport(only_8787))
    assert runtime.settings.auto_detect
    status = asyncio.run(runtime.status())
    assert status.state == "online"
    assert status.base_url == "http://127.0.0.1:8787/v1"


def test_auto_detect_saves_an_unauthorized_hit_too(monkeypatch):
    monkeypatch.setenv("METERLESS_TOKEN", "wrong")
    runtime = MeterlessRuntime(meterless_settings(), Runtime(status=401).transport())
    status = asyncio.run(runtime.status())
    assert status.state == "unauthorized"
    assert status.base_url == "http://127.0.0.1:8088/v1"


def test_token_defaults_to_the_runtime_state_dir(monkeypatch, tmp_path):
    from apps.api.trishul import meterless

    (tmp_path / "proxy-token").write_text("state-token\n")
    monkeypatch.setattr(meterless, "STATE_DIRS", (str(tmp_path),))
    settings = meterless_settings()
    assert (settings.token, settings.token_source) == ("state-token", "runtime")


@pytest.mark.parametrize("code", [401, 403])
def test_rejected_token_is_unauthorized(monkeypatch, code):
    status = asyncio.run(_runtime(Runtime(status=code), monkeypatch).status())
    assert status.state == "unauthorized" and status.process_up


def test_unreachable_runtime_is_offline_even_if_healthz_would_answer(monkeypatch):
    status = asyncio.run(_runtime(Runtime(up=False), monkeypatch).status())
    assert status.state == "offline" and not status.process_up
    status = asyncio.run(_runtime(Runtime(status=500), monkeypatch).status())
    assert status.state == "offline" and status.process_up


def test_routing_modes_auto_by_default_and_nemotron_when_asked():
    assert choose_model(MODELS, "nemotron", None) == "nvidia/nemotron-nano-9b-v2"
    assert choose_model(MODELS, "auto", None) == "meterless/auto"
    assert choose_model(["meterless/fast", "meterless/x-new"], "auto", None) == "meterless/fast"
    assert choose_model(MODELS, "auto", "meterless/text") == "meterless/text"
    with pytest.raises(ConfigError):
        choose_model(["llama"], "nemotron", None)
    with pytest.raises(ConfigError):
        choose_model(MODELS, "auto", "missing")


def test_review_agent_calls_the_chosen_model_with_the_plan_timeout(monkeypatch):
    fake = Runtime()
    runtime = _runtime(fake, monkeypatch, mode="nemotron")
    agent = MeterlessReviewAgent(get_settings(), runtime)
    url, headers, model, timeout = asyncio.run(agent.target())
    assert url == "http://127.0.0.1:8088/v1/chat/completions"
    assert headers["meterless-app"] == "trishul"
    assert headers["meterless-scope"] == "user"
    assert (model, timeout, agent.used_mode) == ("nvidia/nemotron-nano-9b-v2", 180, "nemotron")


def test_review_returns_text_from_meterless_and_the_model_id(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / "app.py").write_text("def run():\n    return 1\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    fake = Runtime()

    class Client(httpx.AsyncClient):
        def __init__(self):
            super().__init__(transport=fake.transport())

    agent = MeterlessReviewAgent(get_settings(), _runtime(fake, monkeypatch), "nemotron", client=Client())
    result = asyncio.run(ReviewOrchestrator([agent]).review(str(repo), "staged"))
    assert [item.title for item in result.findings] == ["Model finding"]
    assert result.model.model == "nvidia/nemotron-nano-9b-v2"
    assert result.model.mode == "nemotron"
    sent = json.loads(next(item for item in fake.requests if item.url.path == "/v1/chat/completions").content)
    assert sent["model"] == "nvidia/nemotron-nano-9b-v2"


def test_meterless_provider_keeps_the_deterministic_specialists(monkeypatch):
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "meterless")
    names = [agent.name for agent in build_agents(get_settings(), "nemotron")]
    assert names[0] == "Meterless Review" and "Bug Agent" in names


def test_status_endpoint_and_placeholder_token_field():
    client = TestClient(app)
    body = client.get("/api/meterless/status").json()
    assert body["state"] == "unauthorized" and body["token_source"] == "none"
    response = client.post("/api/meterless/token", json={"token": "rt-local"})
    assert response.status_code == 400
