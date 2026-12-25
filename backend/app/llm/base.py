"""Provider-neutral contracts for language-model interpretation.

The engine treats every model response as a proposal. Nothing a provider returns is
executed; it must survive validation against the semantic catalog first.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class LLMError(Exception):
    """Base class for provider failures. Messages are safe to show to users."""

    code = "LLM_ERROR"

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class LLMUnavailable(LLMError):
    """Provider not configured, unreachable, or returning server errors."""

    code = "LLM_UNAVAILABLE"


class LLMAuthError(LLMError):
    """Provider rejected the credentials."""

    code = "LLM_AUTH_FAILED"


class LLMTimeout(LLMError):
    """Provider did not answer within the configured timeout."""

    code = "LLM_TIMEOUT"


class LLMInvalidOutput(LLMError):
    """Provider answered, but not with a usable structured proposal."""

    code = "LLM_INVALID_OUTPUT"


class LLMTruncated(LLMInvalidOutput):
    """The provider stopped mid-answer because the token budget ran out."""

    code = "LLM_TRUNCATED"


@dataclass(frozen=True)
class ProviderConfig:
    provider: str
    model: str
    base_url: str
    timeout_seconds: float


@dataclass(frozen=True)
class Completion:
    payload: dict
    model: str
    latency_ms: int


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model: str

    async def complete_json(self, *, system: str, user: str, max_tokens: int = 700) -> Completion:
        """Return a parsed JSON object. Raises an LLMError subclass on failure."""
