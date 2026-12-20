"""Provider registry. Add a provider by implementing ``ModelProvider`` and registering it here."""
from __future__ import annotations

import threading

from ...config import settings
from .base import ModelProvider

_lock = threading.Lock()
_instance: ModelProvider | None = None
_override: ModelProvider | None = None


def get_provider() -> ModelProvider:
    global _instance
    if _override is not None:
        return _override
    with _lock:
        if _instance is None or getattr(_instance, "_configured_for", None) != settings.model_provider:
            name = settings.model_provider.lower()
            if name == "anthropic":
                from .anthropic_provider import AnthropicProvider

                _instance = AnthropicProvider()
            elif name in ("claude_cli", "claude-cli"):
                from .claude_cli_provider import ClaudeCliProvider

                _instance = ClaudeCliProvider()
            elif name in ("llamacpp", "llama.cpp", "llama_cpp"):
                from .llamacpp_provider import LlamaCppProvider

                _instance = LlamaCppProvider()
            elif name == "mock":
                from .mock_provider import MockProvider

                _instance = MockProvider()
            else:
                raise RuntimeError(f"Unknown MODEL_PROVIDER '{settings.model_provider}'. "
                                   "Use 'anthropic', 'claude_cli', 'llamacpp' or 'mock'.")
            _instance._configured_for = settings.model_provider  # type: ignore[attr-defined]
        return _instance


def set_provider_override(provider: ModelProvider | None) -> None:
    """Tests: install a scripted provider."""
    global _override
    _override = provider
