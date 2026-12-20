"""Open-source models through a running llama.cpp server (``llama-server``).

Start the server yourself with any chat model, for example ``llama-server -hf <repo> -c 32768 -np 1``;
this module only talks to its HTTP API (``LLAMACPP_URL``):

* ``/v1/chat/completions`` with ``response_format: json_schema``, which llama.cpp turns into a grammar, so
  the reply can only be JSON of the right shape. The grammar isn't visible to the model, so the schema is
  also written into the system prompt.
* ``/props`` says whether the loaded model can read images. A text-only model never has an image silently
  dropped: scanned pages are flagged, and answers that need an image go to the teacher.
* The proxy settings of the machine are ignored, so answer text goes to the configured address only.

Errors map onto the same classes as the other providers, so the job queue retries and fails the same way.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import PurePosixPath
from typing import Any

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

SCHEMA_RULES = "\n\nReply with one JSON object and nothing else. It must follow this JSON schema:\n"
PROPS_TIMEOUT_S = 10
THINK_RE = re.compile(r"^\s*<think>.*?</think>\s*", re.S)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: answers are sent to the configured server or not at all."""

    def redirect_request(self, *args, **kwargs):
        return None


def _display_name(raw: Any) -> str:
    """A short model name. llama-server may report a full file path, which can contain a user name."""
    name = PurePosixPath(str(raw or "").replace("\\", "/")).name
    return re.sub(r"\.gguf$", "", name, flags=re.I)[:64]


def _error_info(body: bytes) -> tuple[str, str]:
    try:
        err = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return "", ""
    if isinstance(err, dict):
        return str(err.get("type") or ""), str(err.get("message") or "")
    return "", str(err or "")


class LlamaCppProvider:
    name = "llamacpp"
    is_mock = False

    def __init__(self, url: str | None = None, model: str | None = None):
        self.url = (url or settings.llamacpp_url).strip().rstrip("/").removesuffix("/v1")
        parsed = urllib.parse.urlsplit(self.url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise PermanentModelError("LLAMACPP_URL must look like http://127.0.0.1:8080.")
        if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            log.warning("LLAMACPP_URL is not on this computer: answer sheets will be sent to %s.", parsed.hostname)
        self.requested_model = settings.llamacpp_model if model is None else model
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
        self.limiter = RateLimiter(60_000, settings.llamacpp_concurrency)  # a local server has no rate limit
        self.max_parallel = settings.llamacpp_concurrency

    # ------------------------------------------------------------ HTTP

    def _call(self, path: str, body: dict | None = None, timeout: float = PROPS_TIMEOUT_S) -> dict:
        headers = {"Content-Type": "application/json"}
        if settings.llamacpp_api_key:
            headers["Authorization"] = f"Bearer {settings.llamacpp_api_key}"
        req = urllib.request.Request(self.url + path, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise self._classify(e.code, e.read()) from e
        except (urllib.error.URLError, OSError) as e:
            if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
                raise TransientModelError("The local model did not answer in time. Use a smaller model or raise "
                                          "LLAMACPP_TIMEOUT_SECONDS.") from e
            raise TransientModelError(f"Could not reach the llama.cpp server at {self.url}. Start llama-server, "
                                      "then try again.", retry_after=30) from e
        except ValueError as e:
            raise TransientModelError(f"The server at {self.url} did not answer like llama.cpp.") from e
        if not isinstance(data, dict):
            raise TransientModelError(f"The server at {self.url} did not answer like llama.cpp.")
        return data

    def _classify(self, status: int, body: bytes) -> Exception:
        kind, message = _error_info(body)
        low = message.lower()
        if status in (401, 403):
            return PermanentModelError("The llama.cpp server rejected the API key. Check LLAMACPP_API_KEY.")
        if kind == "exceed_context_size_error" or "context size" in low:
            return PermanentModelError("The request is too long for the local model's context. Restart llama-server "
                                       "with a larger -c value (and -np 1).")
        if status == 503:
            return TransientModelError("The llama.cpp server is still loading the model.", retry_after=15)
        if status >= 500 or status in (408, 429):
            return TransientModelError(f"The llama.cpp server failed with error {status}. {message[:200]}".strip())
        return PermanentModelError(f"The llama.cpp server refused the request ({status}). {message[:200]}".strip())

    def props(self) -> dict:
        query = "?" + urllib.parse.urlencode({"model": self.requested_model}) if self.requested_model else ""
        return self._call("/props" + query)

    # ------------------------------------------------------------ ModelProvider

    @property
    def supports_vision(self) -> bool:
        """Asked every time: the server can be restarted with another model. Raises if it can't be reached,
        so a page is retried later instead of being treated as unreadable."""
        return bool((self.props().get("modalities") or {}).get("vision"))

    @property
    def model(self) -> str:
        """Name shown next to marks. Never raises: callers only record it."""
        if self.requested_model:
            return _display_name(self.requested_model)
        try:
            p = self.props()
        except (TransientModelError, PermanentModelError):
            return "local model"
        return _display_name(p.get("model_alias") or p.get("model_path")) or "local model"

    @staticmethod
    def _content(parts: list[ContentPart]) -> list[dict]:
        return [{"type": "image_url", "image_url": {
                    "url": "data:image/png;base64," + base64.standard_b64encode(p.image_png).decode()}}
                if p.type == "image" else {"type": "text", "text": p.text} for p in parts]

    def body(self, request: ModelRequest) -> dict:
        schema = json.dumps(request.schema, separators=(",", ":"))
        body: dict[str, Any] = {
            "messages": [{"role": "system", "content": request.system + SCHEMA_RULES + schema},
                         {"role": "user", "content": self._content(request.parts)}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": request.task, "schema": request.schema, "strict": True}},
            "max_tokens": request.max_tokens or settings.model_max_tokens,
            "temperature": settings.llamacpp_temperature,
            "stream": False,
        }
        if self.requested_model:
            body["model"] = self.requested_model
        thinking = settings.llamacpp_thinking.strip().lower()
        if thinking in ("on", "off"):
            body["chat_template_kwargs"] = {"enable_thinking": thinking == "on"}
        return body

    def generate(self, request: ModelRequest) -> ModelResponse:
        with self.limiter:
            if any(p.type == "image" for p in request.parts) and not self.supports_vision:
                raise ModelRefusalError("This needs a model that can read images, and the local model can't.")
            resp = self._call("/v1/chat/completions", self.body(request), settings.llamacpp_timeout_s)
        choice = (resp.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "length":
            raise ModelOutputError("Model output was cut off (token limit or context size).")
        text = (choice.get("message") or {}).get("content") or ""
        try:
            data = json.loads(THINK_RE.sub("", text))
        except ValueError as e:
            raise ModelOutputError("Model output was not valid JSON.") from e
        if not isinstance(data, dict):
            raise ModelOutputError("Model output was not a JSON object.")
        u = resp.get("usage") or {}
        return ModelResponse(data=data, provider=self.name,
                             model=_display_name(resp.get("model")) or self.model,
                             usage={"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens")})
