"""Score computation. Totals are always derived by the application from criterion marks."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.harness import compute_score
from ..models import Exam, QuestionEvaluation, Submission
from . import choice


def recompute_question(qe: QuestionEvaluation) -> None:
    qe.final_score = compute_score([c.final_marks for c in qe.criteria],
                                   [p.final_marks for p in qe.penalties if p.final_applied], qe.max_marks)


def current_evaluations(db: Session, submission_id: str) -> list[QuestionEvaluation]:
    return list(db.scalars(select(QuestionEvaluation).where(
        QuestionEvaluation.submission_id == submission_id, QuestionEvaluation.is_current.is_(True))))


def main_scores(exam: Exam, qes: list[QuestionEvaluation], attr: str) -> dict[str, float]:
    """Score per main question (sum of its evaluated parts)."""
    by_id = {q.id: q for q in exam.questions}
    out: dict[str, float] = {}
    for qe in qes:
        q = by_id.get(qe.question_id)
        if q is None:
            continue
        m = choice.main_of(q, by_id)
        out[m.id] = out.get(m.id, 0.0) + float(getattr(qe, attr) or 0.0)
    return out


def counted_total(exam: Exam, qes: list[QuestionEvaluation], attr: str) -> float:
    per_main = main_scores(exam, qes, attr)
    if not choice.has_rules(exam):
        return sum(per_main.values())
    keep = choice.counted(exam, per_main)
    return sum(v for k, v in per_main.items() if k in keep)


def recompute_totals(db: Session, sub: Submission) -> None:
    qes = current_evaluations(db, sub.id)
    if not qes:
        sub.total_ai = None
        sub.total_final = None
        return
    sub.total_ai = round(counted_total(sub.exam, qes, "ai_score"), 4)
    sub.total_final = round(counted_total(sub.exam, qes, "final_score"), 4)
