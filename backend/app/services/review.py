"""Teacher review: overrides, approval, reopening and reprocessing.

The AI proposal (``ai_*``) is never modified. Every teacher change updates ``final_*``, writes an
``Override`` row (old → new, who, when) and an audit-log entry, and recomputes the totals.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.harness import is_step_multiple
from ..audit import audit
from ..jobs import queue
from ..models import (
    CriterionEvaluation,
    Exam,
    JobStage,
    Override,
    PenaltyEvaluation,
    PublishedResult,
    QuestionEvaluation,
    Submission,
    SubmissionStatus,
    User,
)
from . import rubric as rubric_svc
from .scoring import recompute_question, recompute_totals

EDITABLE = (SubmissionStatus.evaluated.value, SubmissionStatus.needs_review.value)
VALID_STATUSES = ("satisfied", "partial", "not_satisfied", "unreadable", "cannot_determine")


def _require_editable(sub: Submission) -> None:
    if sub.status not in EDITABLE:
        raise HTTPException(409, f"This script is {sub.status.replace('_', ' ')}; reopen it before editing.")


def _record(db: Session, sub: Submission, user: User, field: str, old: Any, new: Any, *,
            qe: QuestionEvaluation | None = None, ce: CriterionEvaluation | None = None, reason: str = "") -> None:
    if old == new:
        return
    db.add(Override(submission_id=sub.id, question_evaluation_id=qe.id if qe else None,
                    criterion_evaluation_id=ce.id if ce else None, field=field, old_value=old, new_value=new,
                    reason=reason, user_id=user.id))
    audit(db, user_id=user.id, action="evaluation.override", entity_type="criterion" if ce else "question",
          entity_id=(ce or qe).id if (ce or qe) else sub.id, exam_id=sub.exam_id, field=field, old=old, new=new)


def status_for_marks(marks: float, max_marks: float) -> str:
    if marks <= 0:
        return "not_satisfied"
    if marks >= max_marks:
        return "satisfied"
    return "partial"


def update_criterion(db: Session, sub: Submission, ce: CriterionEvaluation, user: User, data: dict[str, Any],
                     mark_step: float) -> None:
    _require_editable(sub)
    qe = ce.question_evaluation
    reason = str(data.get("override_reason", "") or "")
    if "marks" in data and data["marks"] is not None:
        m = float(data["marks"])
        if m < 0 or m > ce.max_marks + 1e-9:
            raise HTTPException(422, f"Marks must be between 0 and {ce.max_marks:g}.")
        if not is_step_multiple(m, mark_step):
            raise HTTPException(422, f"Marks must be a multiple of {mark_step:g}.")
        _record(db, sub, user, "marks", ce.final_marks, m, qe=qe, ce=ce, reason=reason)
        ce.final_marks = m
        if "status" not in data or data["status"] is None:
            new_status = status_for_marks(m, ce.max_marks)
            _record(db, sub, user, "status", ce.final_status, new_status, qe=qe, ce=ce, reason=reason)
            ce.final_status = new_status
    if data.get("status") is not None:
        st = data["status"]
        if st not in VALID_STATUSES:
            raise HTTPException(422, "Unknown status.")
        expected = status_for_marks(ce.final_marks, ce.max_marks)
        if st in ("satisfied", "partial", "not_satisfied") and st != expected:
            raise HTTPException(422, f"Status '{st}' does not match {ce.final_marks:g}/{ce.max_marks:g} marks.")
        if st in ("unreadable", "cannot_determine") and ce.final_marks != 0:
            raise HTTPException(422, "Unreadable / undetermined criteria must have 0 marks.")
        _record(db, sub, user, "status", ce.final_status, st, qe=qe, ce=ce, reason=reason)
        ce.final_status = st
    if data.get("final_reason") is not None:
        _record(db, sub, user, "feedback", ce.final_reason, str(data["final_reason"]), qe=qe, ce=ce, reason=reason)
        ce.final_reason = str(data["final_reason"])
    if data.get("teacher_comment") is not None:
        ce.teacher_comment = str(data["teacher_comment"])
    changed = (ce.final_marks != ce.ai_marks or ce.final_status != ce.ai_status or ce.final_reason != ce.ai_reason)
    ce.overridden = changed
    ce.overridden_by = user.id if changed else None
    ce.overridden_at = datetime.now(timezone.utc) if changed else None
    qe.teacher_edited = True
    recompute_question(qe)
    recompute_totals(db, sub)


def update_penalty(db: Session, sub: Submission, pe: PenaltyEvaluation, qe: QuestionEvaluation, user: User,
                   applied: bool, marks: float | None, mark_step: float) -> None:
    _require_editable(sub)
    m = float(marks if marks is not None else pe.max_marks) if applied else 0.0
    if applied and (m <= 0 or m > pe.max_marks + 1e-9 or not is_step_multiple(m, mark_step)):
        raise HTTPException(422, f"Deduction must be a multiple of {mark_step:g} up to {pe.max_marks:g}.")
    _record(db, sub, user, f"penalty {pe.penalty_key}", [pe.final_applied, pe.final_marks], [applied, m], qe=qe)
    pe.final_applied, pe.final_marks = applied, m
    qe.teacher_edited = True
    recompute_question(qe)
    recompute_totals(db, sub)


def update_question(db: Session, sub: Submission, qe: QuestionEvaluation, user: User, data: dict[str, Any]) -> None:
    _require_editable(sub)
    if data.get("final_feedback") is not None:
        _record(db, sub, user, "question feedback", qe.final_feedback, str(data["final_feedback"]), qe=qe)
        qe.final_feedback = str(data["final_feedback"])
        qe.teacher_edited = True
    if data.get("teacher_note") is not None:
        qe.teacher_note = str(data["teacher_note"])
    if data.get("reviewed") is not None:
        qe.reviewed = bool(data["reviewed"])
        audit(db, user_id=user.id, action="question.review" if qe.reviewed else "question.unreview",
              entity_type="question_evaluation", entity_id=qe.id, exam_id=sub.exam_id, submission_id=sub.id)


def approve(db: Session, sub: Submission, user: User) -> None:
    if sub.status not in EDITABLE:
        raise HTTPException(409, f"Only evaluated scripts can be approved (this one is {sub.status}).")
    exam = db.get(Exam, sub.exam_id)
    assert exam is not None
    rubric_svc.refresh_hashes(db, exam)
    leaves = {q.id: q for q in rubric_svc.leaf_questions(exam)}
    qes = {qe.question_id: qe for qe in db.scalars(select(QuestionEvaluation).where(
        QuestionEvaluation.submission_id == sub.id, QuestionEvaluation.is_current.is_(True)))}
    missing = [q.number for qid, q in leaves.items() if qid not in qes]
    if missing:
        raise HTTPException(409, f"Questions {', '.join(missing)} have no evaluation yet.")
    stale = [leaves[qid].number for qid, qe in qes.items() if qid in leaves and qe.rubric_hash != leaves[qid].rubric_hash]
    if stale:
        raise HTTPException(409, f"The rubric for questions {', '.join(stale)} changed after evaluation. "
                                 "Re-evaluate them before approving.")
    pending = [q.number for qid, q in leaves.items()
               if (qes[qid].requires_review or qes[qid].is_mock or (qes[qid].ai_output or {}).get("failure"))
               and not qes[qid].reviewed]
    if pending:
        raise HTTPException(409, f"Mark flagged questions as reviewed before approving: {', '.join(pending)}.")
    sub.status = SubmissionStatus.approved.value
    sub.approved_by = user.id
    sub.approved_at = datetime.now(timezone.utc)
    recompute_totals(db, sub)
    audit(db, user_id=user.id, action="submission.approve", entity_type="submission", entity_id=sub.id,
          exam_id=sub.exam_id, total=sub.total_final, ai_total=sub.total_ai)
    queue.enqueue(db, sub, JobStage.annotate.value, {"basis": "final"})


def reopen(db: Session, sub: Submission, user: User, reason: str) -> None:
    if sub.status not in (SubmissionStatus.approved.value, SubmissionStatus.published.value):
        raise HTTPException(409, "Only approved or published scripts can be reopened.")
    if sub.status == SubmissionStatus.published.value:
        pr = db.scalar(select(PublishedResult).where(PublishedResult.submission_id == sub.id))
        if pr:
            pr.withdrawn = True
    sub.status = SubmissionStatus.needs_review.value
    sub.approved_at = None
    sub.approved_by = None
    audit(db, user_id=user.id, action="submission.reopen", entity_type="submission", entity_id=sub.id,
          exam_id=sub.exam_id, reason=reason)


def reprocess(db: Session, sub: Submission, user: User, stage: str, question_ids: list[str] | None = None,
              run_id: str | None = None) -> None:
    """Return a script for reprocessing from a given stage (also used for controlled re-evaluation)."""
    if stage not in [s.value for s in JobStage]:
        raise HTTPException(422, "Unknown stage.")
    if sub.status == SubmissionStatus.published.value:
        raise HTTPException(409, "Reopen the published script before reprocessing it.")
    if sub.status == SubmissionStatus.approved.value:
        reopen(db, sub, user, f"reprocess from {stage}")
    queue.cancel_for_submission(db, sub.id)
    params: dict[str, Any] = {"force": True}
    if question_ids:
        params["question_ids"] = question_ids
    if run_id:
        params["run_id"] = run_id
    sub.error = None
    if stage == JobStage.preprocess.value:
        sub.attention_acknowledged = False
    if queue.enqueue(db, sub, stage, params) is None:
        raise HTTPException(409, "This stage is already queued or running for the script.")
    audit(db, user_id=user.id, action="submission.reprocess", entity_type="submission", entity_id=sub.id,
          exam_id=sub.exam_id, stage=stage, questions=question_ids or "all")
