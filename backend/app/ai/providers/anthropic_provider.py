"""Anthropic Claude provider (the only module that imports the Anthropic SDK).

* Structured output via ``output_config.format`` (JSON schema), so the first text block is JSON.
* ``output_config.effort`` controls reasoning depth (Claude Opus 5.5 defaults to "medium"; grading
  is intelligence-sensitive, so the default here is "high").
* Optional server-side refusal fallbacks (``MODEL_FALLBACKS=default``; set ``none`` to disable).
* Credentials come from the environment (ANTHROPIC_API_KEY or an ``ant auth login`` profile).
"""
from __future__ import annotations

import base64
import json
import logging

import anthropic

from ...config import settings
from .base import (
    ContentPart,
    ModelOutputError,
    ModelRefusalError,
    ModelRequest,
    ModelResponse,
    PermanentModelError,
    RateLimiter,
    TransientModelError,
)

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    name = "anthropic"
    is_mock = False
    supports_vision = True

    def __init__(self, model: str | None = None):
        self.model = model or settings.model_name
        self.client = anthropic.Anthropic(timeout=settings.model_timeout_s, max_retries=2)
        self.limiter = RateLimiter(settings.model_requests_per_minute, settings.model_max_concurrency)
        self.max_parallel = settings.model_max_concurrency

    @staticmethod
    def _blocks(parts: list[ContentPart]) -> list[dict]:
        blocks: list[dict] = []
        for p in parts:
            if p.type == "image":
                blocks.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png",
                               "data": base64.standard_b64encode(p.image_png).decode()},
                })
            else:
                blocks.append({"type": "text", "text": p.text})
            if p.cache:
                blocks[-1]["cache_control"] = {"type": "ephemeral"}
        return blocks

    def generate(self, request: ModelRequest) -> ModelResponse:
        kwargs = dict(
            model=self.model,
            max_tokens=request.max_tokens or settings.model_max_tokens,
            system=[{"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": self._blocks(request.parts)}],
            output_config={
                "effort": settings.model_effort,
                "format": {"type": "json_schema", "schema": request.schema},
            },
        )
        use_fallbacks = settings.model_fallbacks.lower() not in ("", "none", "off")
        try:
            with self.limiter:
                if use_fallbacks:
                    resp = self.client.beta.messages.create(
                        betas=[FALLBACK_BETA], fallbacks=settings.model_fallbacks, **kwargs)
                else:
                    resp = self.client.messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            retry_after = None
            try:
                retry_after = float(e.response.headers.get("retry-after", "")) if e.response else None
            except ValueError:
                retry_after = None
            self.limiter.pause_for(retry_after or 20)
            raise TransientModelError("Model provider rate limit reached.", retry_after) from e
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise PermanentModelError("Model provider rejected the credentials. Check ANTHROPIC_API_KEY.") from e
        except anthropic.NotFoundError as e:
            raise PermanentModelError(f"Model '{self.model}' was not found.") from e
        except anthropic.BadRequestError as e:
            raise PermanentModelError(f"Model request was rejected: {e.message}") from e
        except anthropic.APIStatusError as e:
            if e.status_code >= 500 or e.status_code in (408, 409, 429, 529):
                raise TransientModelError(f"Model provider error {e.status_code}.") from e
            raise PermanentModelError(f"Model provider error {e.status_code}: {e.message}") from e
        except (anthropic.APITimeoutError, anthropic.APIConnectionError) as e:
            raise TransientModelError("Could not reach the model provider.") from e

        if resp.stop_reason == "refusal":
            category = getattr(getattr(resp, "stop_details", None), "category", None)
            raise ModelRefusalError(f"The model declined this item (category: {category}).")
        if resp.stop_reason == "max_tokens":
            raise ModelOutputError("Model output was truncated (max_tokens).")
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), None)
        if text is None:
            raise ModelOutputError("Model returned no text block.")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ModelOutputError("Model output was not valid JSON.") from e
        usage = {}
        if getattr(resp, "usage", None) is not None:
            u = resp.usage
            usage = {k: getattr(u, k, None) for k in (
                "input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
        return ModelResponse(data=data, provider=self.name, model=getattr(resp, "model", self.model), usage=usage)
