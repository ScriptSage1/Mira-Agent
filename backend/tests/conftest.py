from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

os.environ.setdefault("WORKER_ENABLED", "false")
os.environ.setdefault("MODEL_PROVIDER", "mock")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ai.providers import set_provider_override  # noqa: E402
from app.ai.providers.base import ModelRequest, ModelResponse, PermanentModelError  # noqa: E402
from app.config import reload_settings  # noqa: E402
from app.db import create_all, init_engine, SessionLocal  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_env(tmp_path):
    reload_settings(data_dir=tmp_path / "data", database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
                    worker_enabled=False, model_provider="mock", eval_consistency_runs=1, model_repair_attempts=2,
                    ocr_engine="model")
    init_engine()
    create_all()
    set_provider_override(None)
    yield
    set_provider_override(None)


@pytest.fixture
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


class ScriptedProvider:
    """Test double for a real (non-demo) model: answers each request with a function of the request."""

    name = "scripted"
    model = "scripted-test-model"
    is_mock = False
    supports_vision = True

    def __init__(self, handlers: dict[str, Callable[[ModelRequest], dict[str, Any]]]):
        self.handlers = handlers
        self.calls: list[ModelRequest] = []

    def generate(self, request: ModelRequest) -> ModelResponse:
        self.calls.append(request)
        h = self.handlers.get(request.task)
        if h is None and request.task == "identify_answers":
            h = follow_labels  # a model that agrees with the student's own labels
        if h is None:
            raise PermanentModelError(f"no handler for {request.task}")
        return ModelResponse(h(request), self.name, self.model)


def follow_labels(req: ModelRequest) -> dict[str, Any]:
    """identify_answers handler that returns the label detector's mapping, as a model that agrees would."""
    heur = req.payload["heuristic"]
    used = {k for keys in heur.values() for k in keys}
    return {"assignments": [{"question_number": q, "segment_ids": keys, "confidence": "high", "note": ""}
                            for q, keys in heur.items() if keys],
            "unassigned_segment_ids": [k for k in req.payload["segment_ids"] if k not in used], "notes": ""}


def keyword_evaluator(keywords: dict[str, tuple[str, str]] | None = None):
    """Return an evaluate handler. ``keywords`` maps criterion key -> (keyword, status). For each criterion the
    first answer segment containing the keyword is cited; otherwise the criterion is not satisfied."""
    def handler(req: ModelRequest) -> dict[str, Any]:
        p = req.payload
        crits = []
        for c in p["criteria"]:
            kw, status = (keywords or {}).get(c["key"], (c["title"].split()[0], "satisfied"))
            seg = next((s for s in p["segments"] if kw.lower() in (s["text"] or "").lower()), None)
            if seg is None:
                crits.append(dict(criterion_key=c["key"], status="not_satisfied", awarded_marks=0,
                                  partial_rule_applied=None, reason="Not found.", evidence=[], requires_review=False,
                                  review_reason=None))
                continue
            marks = c["max_marks"] if status == "satisfied" else c["partial_rules"][0]["marks"] if c["partial_rules"] \
                else c["max_marks"] / 2
            crits.append(dict(criterion_key=c["key"], status=status, awarded_marks=marks,
                              partial_rule_applied=(c["partial_rules"][0]["condition"]
                                                    if status == "partial" and c["partial_rules"] else None),
                              reason=f"Found '{kw}'.", evidence=[{"segment_ids": [seg["id"]], "excerpt": seg["text"][:60]}],
                              requires_review=False, review_reason=None))
        return dict(answer_state="correct_complete", criteria=crits,
                    penalties=[dict(penalty_key=d["key"], applied=False, marks=0, reason="", segment_ids=[])
                               for d in p["penalties"]],
                    overall_feedback="Good work.", unexpected_valid_approach=False, requires_review=False,
                    review_reasons=[])
    return handler


@pytest.fixture
def scripted():
    def install(handlers):
        prov = ScriptedProvider(handlers)
        set_provider_override(prov)
        return prov
    return install


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    with TestClient(app, headers={"X-Requested-With": "MiraAgent"}) as c:
        yield c
