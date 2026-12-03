"""LLM factory: per-config cache, documented refresh, honest availability."""

from __future__ import annotations

import importlib.util

import pytest

from olivia.config import settings
from olivia.config.settings import Settings
from olivia.llm.client import (
    AnthropicClient,
    NullClient,
    OllamaClient,
    get_client,
    refresh_clients,
)

_HAS_ANTHROPIC = importlib.util.find_spec("anthropic") is not None


def test_get_client_cache_clear_alias_still_works():
    get_client.cache_clear()  # conftest contract: must not raise


def test_factory_keys_by_provider_and_base_url(monkeypatch):
    monkeypatch.setattr(settings.llm, "provider", "ollama")
    monkeypatch.setattr(settings.llm, "ollama_base_url", "http://localhost:11434")
    first = get_client()
    assert isinstance(first, OllamaClient)

    monkeypatch.setattr(settings.llm, "ollama_base_url", "http://example.invalid:11434")
    second = get_client()
    assert isinstance(second, OllamaClient)
    assert second is not first  # a tier-only cache would return the stale client here
    assert second.base_url == "http://example.invalid:11434"


def test_refresh_clients_rebuilds(monkeypatch):
    monkeypatch.setattr(settings.llm, "provider", "none")
    assert isinstance(get_client(), NullClient)
    refresh_clients()
    assert isinstance(get_client(), NullClient)


def test_anthropic_key_loads_from_standard_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OLIVIA_ANTHROPIC_API_KEY", raising=False)
    dotenv = tmp_path / ".env"
    dotenv.write_text("ANTHROPIC_API_KEY=file-placeholder\n", encoding="utf-8")

    assert Settings(_env_file=dotenv).resolved_anthropic_key() == "file-placeholder"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "environment-placeholder")
    assert Settings(_env_file=dotenv).resolved_anthropic_key() == "environment-placeholder"
    explicit = Settings(_env_file=dotenv, anthropic_api_key="explicit-placeholder")
    assert explicit.resolved_anthropic_key() == "explicit-placeholder"


def test_anthropic_available_requires_key(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert AnthropicClient().available is False


@pytest.mark.skipif(not _HAS_ANTHROPIC, reason="anthropic SDK not installed")
def test_anthropic_available_with_key(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test-key")
    assert AnthropicClient().available is True


def test_ollama_probe_has_ttl_not_permanent_memo(monkeypatch):
    import httpx

    calls = []

    def _offline(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("offline")

    monkeypatch.setattr(httpx, "get", _offline)
    client = OllamaClient(base_url="http://localhost:11434")
    assert client.available is False
    assert client.available is False
    assert len(calls) == 1  # second read served from the TTL window

    client._reachable_at -= 61.0  # expire the TTL window
    assert client.available is False
    assert len(calls) == 2  # re-probed instead of memoised forever


def test_ollama_available_requires_http_200(monkeypatch):
    import httpx

    class _Resp:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _Resp(503))
    client = OllamaClient(base_url="http://localhost:11434")
    assert client.available is False

    client._reachable_at -= 61.0
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _Resp(200))
    assert client.available is True


def test_ollama_available_checks_configured_model_installed(monkeypatch):
    import httpx

    class _JsonResp:
        def __init__(self, models: list[dict[str, str]]) -> None:
            self.status_code = 200
            self._models = models

        def json(self) -> dict[str, object]:
            return {"models": self._models}

    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _JsonResp([]))
    client = OllamaClient(model="llama3.1:8b", base_url="http://localhost:11434")
    assert client.available is False

    client._reachable_at -= 61.0
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _JsonResp([{"name": "qwen2.5:7b"}]))
    assert client.available is False

    client._reachable_at -= 61.0
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _JsonResp([{"name": "llama3.1:8b"}]))
    assert client.available is True

    # Tagless model name matches "<model>:latest" in Ollama's /api/tags payload
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: _JsonResp([{"name": "llama3.1:latest"}]))
    tagless = OllamaClient(model="llama3.1", base_url="http://localhost:11434")
    assert tagless.available is True


def test_info_cli_lists_backend_availability(monkeypatch):
    from typer.testing import CliRunner

    from olivia.__main__ import app
    from olivia.llm import client as llm_client

    monkeypatch.setattr(
        llm_client,
        "backend_availability",
        lambda: {"anthropic": True, "ollama": True},
    )
    result = CliRunner().invoke(app, ["info"])
    assert result.exit_code == 0
    assert "Active backend" in result.output
    assert "Backend available" in result.output
    assert "Available backends" in result.output
    assert "anthropic, ollama" in result.output
    assert "Ollama model" in result.output
