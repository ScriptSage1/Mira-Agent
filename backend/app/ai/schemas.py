"""JSON schemas sent to the model and pydantic models that re-validate every response.

The JSON schemas use only features supported by structured outputs (no numeric bounds); bounds,
mark steps, ID sets and consistency rules are enforced by ``harness.validate_evaluation``.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

NULLABLE_STR = {"anyOf": [{"type": "string"}, {"type": "null"}]}

CRITERION_STATUSES = ["satisfied", "partial", "not_satisfied", "unreadable", "cannot_determine"]
ANSWER_STATES = [
    "correct_complete",        # correct and complete
    "correct_incomplete",      # correct but incomplete
    "minor_errors",            # conceptually correct with minor mistakes
    "incorrect",               # incorrect explanation
    "irrelevant",              # content does not address the question
    "missing",                 # no answer found
    "unreadable",              # content present but cannot be read
    "ambiguous",               # cannot be interpreted reliably
]


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or list(props),
            "additionalProperties": False}


EVALUATION_SCHEMA = _obj({
    "answer_state": {"type": "string", "enum": ANSWER_STATES},
    "criteria": {"type": "array", "items": _obj({
        "criterion_key": {"type": "string"},
        "status": {"type": "string", "enum": CRITERION_STATUSES},
        "awarded_marks": {"type": "number"},
        "partial_rule_applied": NULLABLE_STR,
        "reason": {"type": "string"},
        "evidence": {"type": "array", "items": _obj({
            "segment_ids": {"type": "array", "items": {"type": "string"}},
            "excerpt": {"type": "string"},
        })},
        "requires_review": {"type": "boolean"},
        "review_reason": NULLABLE_STR,
    })},
    "penalties": {"type": "array", "items": _obj({
        "penalty_key": {"type": "string"},
        "applied": {"type": "boolean"},
        "marks": {"type": "number"},
        "reason": {"type": "string"},
        "segment_ids": {"type": "array", "items": {"type": "string"}},
    })},
    "overall_feedback": {"type": "string"},
    "unexpected_valid_approach": {"type": "boolean"},
    "requires_review": {"type": "boolean"},
    "review_reasons": {"type": "array", "items": {"type": "string"}},
})

IDENTIFY_SCHEMA = _obj({
    "assignments": {"type": "array", "items": _obj({
        "question_number": {"type": "string"},
        "segment_ids": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "note": {"type": "string"},
    })},
    "unassigned_segment_ids": {"type": "array", "items": {"type": "string"}},
    "notes": {"type": "string"},
})

OCR_SCHEMA = _obj({
    "orientation": {"type": "string", "enum": [
        "upright", "rotated_90_clockwise", "rotated_180", "rotated_90_counterclockwise"]},
    "regions": {"type": "array", "items": _obj({
        "region_number": {"type": "integer"},
        "kind": {"type": "string", "enum": ["text", "equation", "figure", "table", "crossed_out", "blank"]},
        "transcription": {"type": "string"},
        "legible": {"type": "string", "enum": ["yes", "partly", "no"]},
    })},
    "page_notes": {"type": "string"},
})

QUESTION_PAPER_SCHEMA = _obj({
    "questions": {"type": "array", "items": _obj({
        "number": {"type": "string"},
        "parent_number": NULLABLE_STR,
        "text": {"type": "string"},
        "max_marks": {"anyOf": [{"type": "number"}, {"type": "null"}]},
        "question_type": {"type": "string", "enum": [
            "descriptive", "mathematical", "programming", "diagram", "multi_step", "short"]},
    })},
    "answer_count": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
    "choice_groups": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
})

MARKING_SCHEME_SCHEMA = _obj({
    "rubrics": {"type": "array", "items": _obj({
        "question_number": {"type": "string"},
        "criteria": {"type": "array", "items": _obj({
            "title": {"type": "string"},
            "max_marks": {"type": "number"},
            "description": {"type": "string"},
            "partial_rules": {"type": "array", "items": _obj({
                "condition": {"type": "string"},
                "marks": {"type": "number"},
            })},
            "alternatives": {"type": "string"},
        })},
    })},
    "general_notes": {"type": "array", "items": {"type": "string"}},
    "unreadable": {"type": "array", "items": {"type": "string"}},
})


# ---------------------------------------------------------------- strict re-validation models

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceOut(_Strict):
    segment_ids: list[str]
    excerpt: str


class CriterionOut(_Strict):
    criterion_key: str
    status: Literal["satisfied", "partial", "not_satisfied", "unreadable", "cannot_determine"]
    awarded_marks: float
    partial_rule_applied: Optional[str]
    reason: str
    evidence: list[EvidenceOut]
    requires_review: bool
    review_reason: Optional[str]


class PenaltyOut(_Strict):
    penalty_key: str
    applied: bool
    marks: float
    reason: str
    segment_ids: list[str]


class EvaluationOut(_Strict):
    answer_state: Literal[
        "correct_complete", "correct_incomplete", "minor_errors", "incorrect",
        "irrelevant", "missing", "unreadable", "ambiguous"]
    criteria: list[CriterionOut]
    penalties: list[PenaltyOut]
    overall_feedback: str
    unexpected_valid_approach: bool
    requires_review: bool
    review_reasons: list[str]


class AssignmentOut(_Strict):
    question_number: str
    segment_ids: list[str]
    confidence: Literal["high", "medium", "low"]
    note: str


class IdentifyOut(_Strict):
    assignments: list[AssignmentOut]
    unassigned_segment_ids: list[str]
    notes: str


class OcrRegionOut(_Strict):
    region_number: int
    kind: Literal["text", "equation", "figure", "table", "crossed_out", "blank"]
    transcription: str
    legible: Literal["yes", "partly", "no"]


class OcrOut(_Strict):
    orientation: Literal["upright", "rotated_90_clockwise", "rotated_180", "rotated_90_counterclockwise"]
    regions: list[OcrRegionOut]
    page_notes: str


class PaperQuestionOut(_Strict):
    number: str
    parent_number: Optional[str]
    text: str
    max_marks: Optional[float]
    question_type: Literal["descriptive", "mathematical", "programming", "diagram", "multi_step", "short"]


class QuestionPaperOut(_Strict):
    questions: list[PaperQuestionOut] = Field(default_factory=list)
    answer_count: Optional[int] = None
    choice_groups: list[list[str]] = Field(default_factory=list)


class SchemePartialOut(_Strict):
    condition: str
    marks: float


class SchemeCriterionOut(_Strict):
    title: str
    max_marks: float
    description: str
    partial_rules: list[SchemePartialOut] = Field(default_factory=list)
    alternatives: str = ""


class SchemeRubricOut(_Strict):
    question_number: str
    criteria: list[SchemeCriterionOut] = Field(default_factory=list)


class MarkingSchemeOut(_Strict):
    rubrics: list[SchemeRubricOut] = Field(default_factory=list)
    general_notes: list[str] = Field(default_factory=list)
    unreadable: list[str] = Field(default_factory=list)
