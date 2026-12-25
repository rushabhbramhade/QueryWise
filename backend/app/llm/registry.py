"""Provider selection. Add a provider here without touching the query engine."""

from __future__ import annotations

from ..config import Settings
from .base import LLMUnavailable, ProviderConfig
from .openai_compatible import OpenAICompatibleProvider

OPENAI_COMPATIBLE_PROVIDERS = {"nvidia", "openai", "openai_compatible", "azure_openai", "vllm", "ollama"}


def provider_config(settings: Settings) -> ProviderConfig:
    return ProviderConfig(
        provider=settings.llm_provider,
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        timeout_seconds=settings.llm_timeout_seconds,
    )


def build_provider(settings: Settings) -> OpenAICompatibleProvider | None:
    """Return a provider, or None when interpretation should stay rule-based."""
    if not settings.llm_api_key:
        return None
    if settings.llm_provider.lower() not in OPENAI_COMPATIBLE_PROVIDERS:
        raise LLMUnavailable(
            f"Unsupported LLM_PROVIDER '{settings.llm_provider}'.",
            detail="Supported values: " + ", ".join(sorted(OPENAI_COMPATIBLE_PROVIDERS)),
        )
    return OpenAICompatibleProvider(provider_config(settings), settings.llm_api_key)


def describe_configuration(settings: Settings) -> dict:
    """Diagnostics without secrets: never include the key itself."""
    return {
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "base_url": settings.llm_base_url,
        "timeout_seconds": settings.llm_timeout_seconds,
        "configured": bool(settings.llm_api_key),
    }
