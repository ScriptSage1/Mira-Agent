"""Stage handlers. Each stage is a separate job so it can be retried independently.

preprocess → identify → evaluate → annotate(ai draft)
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.providers import get_provider
from ..ai.providers.base import ModelRefusalError, PermanentModelError, TransientModelError
from ..models import (
    EvaluationRun,
    Job,
    JobStage,
    QuestionAssignment,
    QuestionEvaluation,
    Submission,
    SubmissionStatus,
)
from ..pipeline.annotate import annotate_submission
from ..pipeline.identify import identify_submission
from ..pipeline.preprocess import preprocess_submission
from ..services.evaluation import evaluate_submission
from . import queue

log = logging.getLogger(__name__)

LOCKED_STATUSES = (SubmissionStatus.approved.value, SubmissionStatus.published.value)


class StageError(Exception):
    def __init__(self, message: str, retryable: bool, retry_after: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


def _blocking(flags: list[dict]) -> list[dict]:
    return [f for f in flags if f.get("severity") == "blocking"]


def run_preprocess(db: Session, job: Job, sub: Submission) -> str:
    flags = preprocess_submission(db, sub, get_provider())
    blocking = [f for f in flags if f.severity == "blocking"]
    if blocking:
        sub.status = SubmissionStatus.needs_attention.value
        return f"needs attention: {blocking[0].code}"
    queue.enqueue(db, sub, JobStage.identify.value, job.params)
    return f"{sub.page_count} page(s) preprocessed"


def run_identify(db: Session, job: Job, sub: Submission) -> str:
    flags = identify_submission(db, sub, get_provider())
    sub.flags = [f for f in (sub.flags or []) if f.get("code") not in
                 ("unassigned_content", "no_question_labels", "identification_fallback",
                  "identification_repaired")] + [f.as_dict() for f in flags]
    if any(f.severity == "blocking" for f in flags):
        sub.status = SubmissionStatus.needs_attention.value
        return "needs attention: answers could not be matched to questions"
    queue.enqueue(db, sub, JobStage.evaluate.value, job.params)
    return "answers identified"


def run_evaluate(db: Session, job: Job, sub: Submission) -> str:
    if sub.status in LOCKED_STATUSES and not job.params.get("force"):
        return "skipped: script already approved"
    run = db.get(EvaluationRun, job.params.get("run_id")) if job.params.get("run_id") else None
    question_ids = job.params.get("question_ids")
    evaluate_submission(db, sub, get_provider(), run, question_ids)
    queue.enqueue(db, sub, JobStage.annotate.value, {"basis": "ai"})
    return "evaluated"


def run_annotate(db: Session, job: Job, sub: Submission) -> str:
    basis = job.params.get("basis", "ai")
    annotate_submission(db, sub, basis)
    if basis == "ai" and sub.status not in LOCKED_STATUSES:
        qes = db.scalars(select(QuestionEvaluation).where(
            QuestionEvaluation.submission_id == sub.id, QuestionEvaluation.is_current.is_(True))).all()
        warn = [f for f in (sub.flags or []) if f.get("severity") == "warning"]
        assign_review = db.scalars(select(QuestionAssignment).where(
            QuestionAssignment.submission_id == sub.id, QuestionAssignment.needs_review.is_(True))).first()
        review = any(q.requires_review for q in qes) or bool(warn) or assign_review is not None
        sub.status = (SubmissionStatus.needs_review if review else SubmissionStatus.evaluated).value
    return f"annotated ({basis})"


HANDLERS = {
    JobStage.preprocess.value: run_preprocess,
    JobStage.identify.value: run_identify,
    JobStage.evaluate.value: run_evaluate,
    JobStage.annotate.value: run_annotate,
}


def execute(db: Session, job: Job) -> None:
    """Run one claimed job inside the caller's session and record the outcome."""
    sub = db.get(Submission, job.submission_id)
    if sub is None:
        queue.complete(db, job, "skipped: script deleted")
        db.commit()
        return
    handler = HANDLERS[job.stage]
    if sub.status not in LOCKED_STATUSES:
        sub.status = SubmissionStatus.processing.value
    db.commit()
    try:
        message = handler(db, job, sub)
        queue.complete(db, job, message)
        db.commit()
    except Exception as exc:  # noqa: BLE001 — every failure is recorded, none is swallowed silently
        db.rollback()
        job = db.get(Job, job.id)
        sub = db.get(Submission, job.submission_id)
        retryable, retry_after = True, None
        if isinstance(exc, TransientModelError):
            retry_after = exc.retry_after
            msg = str(exc)
        elif isinstance(exc, (PermanentModelError, ModelRefusalError)):
            retryable = False
            msg = str(exc)
        elif isinstance(exc, StageError):
            retryable, retry_after, msg = exc.retryable, exc.retry_after, str(exc)
        else:
            log.exception("job %s (%s) crashed", job.id, job.stage)
            msg = f"{type(exc).__name__}: {exc}"
        will_retry = queue.fail(db, job, msg, retryable=retryable, retry_after=retry_after)
        if sub is not None and sub.status not in LOCKED_STATUSES:
            sub.status = SubmissionStatus.queued.value if will_retry else SubmissionStatus.failed.value
            if not will_retry:
                sub.error = f"{job.stage} failed: {msg}"
        db.commit()
