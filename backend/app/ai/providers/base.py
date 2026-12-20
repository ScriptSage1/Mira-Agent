"""Provider-neutral model interface.

Business logic only talks to ``ModelProvider.generate``. Provider modules translate a
``ModelRequest`` into their own API calls and map their errors onto the classes below, which the
job system uses to decide between retrying (transient) and failing/flagging (permanent).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass
class ContentPart:
    type: Literal["text", "image"]
    text: str = ""
    image_png: bytes = b""
    cache: bool = False  # hint: stable prefix worth caching (e.g. rubric shared by all scripts)


@dataclass
class ModelRequest:
    task: str                      # "evaluate_question" | "identify_answers" | "ocr_page" | "parse_question_paper"
    system: str
    parts: list[ContentPart]
    schema: dict[str, Any]         # JSON schema the output must follow
    # Structured copy of the inputs. Real providers ignore it; the demo provider needs it because
    # it does not read prompts.
    payload: dict[str, Any] = field(default_factory=dict)
    max_tokens: int | None = None


@dataclass
class ModelResponse:
    data: dict[str, Any]
    provider: str
    model: str
    usage: dict[str, Any] = field(default_factory=dict)


class ModelError(Exception):
    pass


class TransientModelError(ModelError):
    """Rate limits, overload, timeouts, connection failures: retry later."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class PermanentModelError(ModelError):
    """Configuration or request errors that retrying will not fix."""


class ModelRefusalError(ModelError):
    """The model declined; the item must go to a human."""


class ModelOutputError(ModelError):
    """Output was not valid JSON / was truncated."""


class ModelProvider(Protocol):
    name: str
    model: str
    is_mock: bool
    supports_vision: bool
    # Optional ``max_parallel: int``: calls one script may have in flight at once (1 if absent).

    def generate(self, request: ModelRequest) -> ModelResponse: ...


class RateLimiter:
    """Process-wide limiter: at most ``concurrency`` calls in flight and ``per_minute`` starts per minute."""

    def __init__(self, per_minute: int, concurrency: int):
        self.interval = 60.0 / max(per_minute, 1)
        self.sem = threading.BoundedSemaphore(max(concurrency, 1))
        self._lock = threading.Lock()
        self._next = 0.0
        self._paused_until = 0.0

    def pause_for(self, seconds: float) -> None:
        with self._lock:
            self._paused_until = max(self._paused_until, time.monotonic() + seconds)

    def __enter__(self):
        self.sem.acquire()
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next, self._paused_until)
            self._next = start + self.interval
        delay = start - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        return self

    def __exit__(self, *exc):
        self.sem.release()
        return False
