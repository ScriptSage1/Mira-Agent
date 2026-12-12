"""Score computation. Totals are always derived by the application from criterion marks."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.harness import compute_score
from ..models import QuestionEvaluation, Submission


def recompute_question(qe: QuestionEvaluation) -> None:
    qe.final_score = compute_score([c.final_marks for c in qe.criteria],
                                   [p.final_marks for p in qe.penalties if p.final_applied], qe.max_marks)


def current_evaluations(db: Session, submission_id: str) -> list[QuestionEvaluation]:
    return list(db.scalars(select(QuestionEvaluation).where(
        QuestionEvaluation.submission_id == submission_id, QuestionEvaluation.is_current.is_(True))))


def recompute_totals(db: Session, sub: Submission) -> None:
    qes = current_evaluations(db, sub.id)
    if not qes:
        sub.total_ai = None
        sub.total_final = None
        return
    sub.total_ai = round(sum(q.ai_score for q in qes), 4)
    sub.total_final = round(sum(q.final_score for q in qes), 4)
