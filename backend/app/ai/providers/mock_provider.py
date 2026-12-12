"""DEMO provider — not an AI evaluation.

Used when MODEL_PROVIDER=mock (the default when no model is configured) and in tests. It
produces schema-valid output with a transparent keyword-overlap heuristic so the whole workflow
can be exercised without a model. Every evaluation it produces is stored with ``is_mock=True``,
is labelled "DEMO" in its reasons, is flagged for review, and the UI shows a demo-mode banner.
It cannot read images, so it never performs OCR.
"""
from __future__ import annotations

import math
import re

from .base import ModelRequest, ModelResponse, PermanentModelError

DEMO_PREFIX = "[DEMO: keyword overlap, not an AI judgement] "

_STOP = set("""a an the and or of to in on for with by is are was were be been being this that these those it its
as at from into than then there their which who whom what when where why how all any each every some such
not no nor only own same so too very can will just should would could may might must shall explain describe
write give state define discuss briefly answer question marks mark correct correctly student students using use
used one two three also between about example examples e g i e""".split())


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9\-]{2,}", text.lower())
    out = set()
    for w in words:
        if w in _STOP:
            continue
        out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


def _round_step(value: float, step: float) -> float:
    return math.floor(value / step + 1e-9) * step


class MockProvider:
    name = "mock"
    model = "demo-keyword-heuristic"
    is_mock = True
    supports_vision = False

    def generate(self, request: ModelRequest) -> ModelResponse:
        if request.task == "evaluate_question":
            return ModelResponse(self._evaluate(request.payload), self.name, self.model)
        if request.task == "identify_answers":
            # Demo mode relies on the deterministic label detector only.
            raise PermanentModelError("Demo provider does not identify answers.")
        raise PermanentModelError(f"Demo provider cannot perform '{request.task}' (no OCR / vision).")

    def _evaluate(self, p: dict) -> dict:
        step = float(p.get("mark_step") or 0.5)
        segments = [s for s in p.get("segments", []) if s.get("text")]
        crit_out = []
        any_content = bool(segments)
        for c in p["criteria"]:
            target = _tokens(" ".join([c["title"], c.get("description", ""), c.get("full_credit", ""),
                                       c.get("alternatives", "")]))
            scored = []
            for s in segments:
                overlap = len(target & _tokens(s["text"]))
                if overlap:
                    scored.append((overlap, s))
            scored.sort(key=lambda t: -t[0])
            hit = sum(o for o, _ in scored[:3])
            ratio = hit / max(4, min(len(target), 10)) if target else 0.0
            mx = float(c["max_marks"])
            if ratio >= 0.6:
                status, marks = "satisfied", mx
            elif ratio >= 0.25:
                status = "partial"
                rule_marks = [float(r["marks"]) for r in c.get("partial_rules", []) if 0 < float(r["marks"]) < mx]
                marks = rule_marks[0] if rule_marks else _round_step(mx / 2, step)
                if marks <= 0:
                    status, marks = "not_satisfied", 0.0
            else:
                status, marks = "not_satisfied", 0.0
            evidence = []
            if status != "not_satisfied":
                for _, s in scored[:2]:
                    evidence.append({"segment_ids": [s["id"]], "excerpt": s["text"][:80]})
            crit_out.append({
                "criterion_key": c["key"],
                "status": status,
                "awarded_marks": marks,
                "partial_rule_applied": None,
                "reason": DEMO_PREFIX + (
                    f"{len(scored)} segment(s) share rubric keywords." if scored else "No rubric keywords found."),
                "evidence": evidence,
                "requires_review": True,
                "review_reason": "Demo mode: marks were not produced by an AI model.",
            })
        penalties = [{"penalty_key": d["key"], "applied": False, "marks": 0, "reason": "Not assessed in demo mode.",
                      "segment_ids": []} for d in p.get("penalties", [])]
        total = sum(c["awarded_marks"] for c in crit_out)
        state = "missing" if not any_content else ("correct_complete" if total >= p.get("question_max", 1) else
                                                   "correct_incomplete" if total > 0 else "incorrect")
        return {
            "answer_state": state,
            "criteria": crit_out,
            "penalties": penalties,
            "overall_feedback": DEMO_PREFIX + "Configure a model provider for real evaluation.",
            "unexpected_valid_approach": False,
            "requires_review": True,
            "review_reasons": ["Demo mode: this proposal was produced by keyword matching, not an AI model."],
        }
