"""OpenAI-compatible chat completions client.

NVIDIA's hosted endpoints, OpenAI and most self-hosted gateways speak this protocol, so one
client covers them. The API key never leaves the backend process.
"""

from __future__ import annotations

import json
import time

import httpx

from .base import (
    Completion,
    LLMAuthError,
    LLMInvalidOutput,
    LLMTimeout,
    LLMTruncated,
    LLMUnavailable,
    ProviderConfig,
)


class OpenAICompatibleProvider:
    def __init__(self, config: ProviderConfig, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        self.name = config.provider
        self.model = config.model
        self.base_url = config.base_url.rstrip("/")
        self.timeout = config.timeout_seconds
        self._api_key = api_key
        self._client = client

    def _redact(self, text: str) -> str:
        if self._api_key and self._api_key in text:
            return text.replace(self._api_key, "[redacted]")
        return text

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    async def complete_json(self, *, system: str, user: str, max_tokens: int = 700) -> Completion:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "top_p": 0.9,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        started = time.perf_counter()
        client = self._client or httpx.AsyncClient(timeout=self.timeout)
        try:
            response = await client.post(
                f"{self.base_url}/chat/completions", headers=self._headers(), json=body, timeout=self.timeout
            )
        except httpx.TimeoutException as exc:
            raise LLMTimeout("The language model did not respond in time.", detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailable("The language model is unreachable right now.", detail=str(exc)) from exc
        finally:
            if self._client is None:
                await client.aclose()

        latency_ms = int((time.perf_counter() - started) * 1000)
        if response.status_code in {401, 403}:
            raise LLMAuthError("The language model rejected the configured credentials.")
        if response.status_code == 404:
            raise LLMUnavailable("The configured language model is not available at this endpoint.")
        if response.status_code == 429 or response.status_code >= 500:
            raise LLMUnavailable("The language model is temporarily unavailable.")
        if response.status_code >= 400:
            # Provider error bodies sometimes echo the credential; never let that reach a log.
            raise LLMUnavailable(
                "The language model request was rejected.", detail=self._redact(response.text)[:300]
            )

        try:
            choice = response.json()["choices"][0]
            message = choice["message"]["content"]
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise LLMInvalidOutput("The language model returned an unexpected response.", detail=str(exc)) from exc
        if choice.get("finish_reason") == "length":
            raise LLMTruncated("The language model ran out of output budget.")

        return Completion(payload=_loads_object(message), model=self.model, latency_ms=latency_ms)


def _loads_object(content: str | None) -> dict:
    if not content:
        raise LLMInvalidOutput("The language model returned an empty response.")
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{") :] if "{" in text else text
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMInvalidOutput("The language model did not return valid JSON.", detail=str(exc)) from exc
    if not isinstance(payload, dict):
        raise LLMInvalidOutput("The language model returned JSON that is not an object.")
    return payload
