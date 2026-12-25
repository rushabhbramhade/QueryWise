"""Provider configuration and transport behaviour. No live API calls."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.config import Settings
from app.llm import (
    LLMAuthError,
    LLMInvalidOutput,
    LLMTimeout,
    LLMTruncated,
    LLMUnavailable,
    build_provider,
    describe_configuration,
)
from app.llm.base import ProviderConfig
from app.llm.openai_compatible import OpenAICompatibleProvider


def _settings(**overrides) -> Settings:
    base = {
        "llm_provider": "nvidia",
        "llm_api_key": "test-key",
        "llm_base_url": "https://integrate.api.nvidia.com/v1",
        "llm_model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "llm_timeout_seconds": 60,
    }
    return Settings(**{**base, **overrides})


def _provider(handler, **overrides) -> OpenAICompatibleProvider:
    settings = _settings(**overrides)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider(
        ProviderConfig(
            settings.llm_provider, settings.llm_model, settings.llm_base_url, settings.llm_timeout_seconds
        ),
        settings.llm_api_key or "",
        client=client,
    )


def _completion(content: str, finish_reason: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": finish_reason}]
        },
    )


def test_provider_uses_nvidia_endpoint_and_model_from_settings():
    provider = build_provider(_settings())

    assert provider is not None
    assert provider.base_url == "https://integrate.api.nvidia.com/v1"
    assert provider.model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert provider.timeout == 60


def test_api_key_is_read_from_environment_not_hardcoded():
    provider = build_provider(_settings(llm_api_key="env-supplied-key"))

    assert provider is not None
    assert provider._api_key == "env-supplied-key"


def test_missing_api_key_disables_the_provider():
    assert build_provider(_settings(llm_api_key=None)) is None


def test_unknown_provider_is_reported():
    with pytest.raises(LLMUnavailable):
        build_provider(_settings(llm_provider="not-a-provider"))


def test_configuration_report_never_contains_the_key():
    report = describe_configuration(_settings(llm_api_key="super-secret-value"))

    assert report["configured"] is True
    assert "super-secret-value" not in str(report)


def test_request_uses_openai_compatible_chat_completions():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = request.read().decode()
        return _completion('{"intent_type": "business_query"}')

    provider = _provider(handler)
    asyncio.run(provider.complete_json(system="s", user="u"))

    assert seen["url"].endswith("/chat/completions")
    assert seen["auth"].startswith("Bearer ")
    assert '"response_format"' in seen["body"]
    assert "nvidia/nemotron-3.5-super-vl-120b-a12b" in seen["body"]


def test_timeout_is_reported_as_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("too slow", request=request)

    with pytest.raises(LLMTimeout):
        asyncio.run(_provider(handler).complete_json(system="s", user="u"))


def test_authentication_error_is_distinct():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "invalid api key"})

    with pytest.raises(LLMAuthError):
        asyncio.run(_provider(handler).complete_json(system="s", user="u"))


def test_server_error_is_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream unavailable")

    with pytest.raises(LLMUnavailable):
        asyncio.run(_provider(handler).complete_json(system="s", user="u"))


def test_unknown_model_is_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "model not found"})

    with pytest.raises(LLMUnavailable):
        asyncio.run(_provider(handler).complete_json(system="s", user="u"))


def test_provider_error_bodies_are_redacted():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="bad request for key test-key (secret)")

    with pytest.raises(LLMUnavailable) as excinfo:
        asyncio.run(_provider(handler).complete_json(system="s", user="u"))

    assert "test-key" not in (excinfo.value.detail or "")


def test_invalid_json_is_rejected():
    with pytest.raises(LLMInvalidOutput):
        asyncio.run(_provider(lambda r: _completion("this is not json")).complete_json(system="s", user="u"))


def test_json_array_is_rejected():
    with pytest.raises(LLMInvalidOutput):
        asyncio.run(_provider(lambda r: _completion("[1, 2, 3]")).complete_json(system="s", user="u"))


def test_truncated_answer_is_flagged():
    with pytest.raises(LLMTruncated):
        asyncio.run(
            _provider(lambda r: _completion('{"intent_type": "business_qu', finish_reason="length")).complete_json(
                system="s", user="u"
            )
        )


def test_fenced_json_is_accepted():
    fenced = '```json\n{"intent_type": "unsupported"}\n```'
    completion = asyncio.run(_provider(lambda r: _completion(fenced)).complete_json(system="s", user="u"))

    assert completion.payload == {"intent_type": "unsupported"}
