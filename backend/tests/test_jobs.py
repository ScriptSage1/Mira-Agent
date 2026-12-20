"""Job queue: retries, back-off, failure visibility, dedupe, leases and duplicate-evaluation guards."""
from __future__ import annotations

import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.ai.providers.base import TransientModelError
from app.demo import sample_docs as sd
from app.jobs import queue, worker
from app.jobs.worker import drain, run_once
from app.models import (
    Job,
    JobStage,
    JobStatus,
    QuestionEvaluation,
    Submission,
    SubmissionStatus,
)
from tests.conftest import keyword_evaluator
from tests.helpers import make_exam, make_user, upload

ORDER = ["1", "2a", "2b", "3", "4"]


def _setup(db):
    t = make_user(db)
    exam = make_exam(db, t)
    upload(db, exam, t, [("22CS001.pdf", sd.typed_script("22CS001", "A", sd.STRONG, ORDER))])
    sub = db.scalar(select(Submission))
    return t, exam, sub


def _start(db, sub):
    queue.enqueue(db, sub, JobStage.preprocess.value)
    db.commit()


def _current_counts(db, sub_id):
    return dict(db.execute(select(QuestionEvaluation.question_id, func.count()).where(
        QuestionEvaluation.submission_id == sub_id, QuestionEvaluation.is_current.is_(True))
        .group_by(QuestionEvaluation.question_id)).all())


def test_transient_errors_retry_with_backoff_then_fail_visibly(db, scripted):
    def flaky(req):
        raise TransientModelError("overloaded")
    scripted({"evaluate_question": flaky})
    _, exam, sub = _setup(db)
    _start(db, sub)
    drain()  # preprocess + identify succeed, evaluate fails once and is rescheduled
    db.expire_all()
    job = db.scalar(select(Job).where(Job.stage == JobStage.evaluate.value))
    assert job.status == JobStatus.queued.value and job.attempts == 1 and "overloaded" in job.last_error
    delay = (queue._aware(job.run_after) - queue.now()).total_seconds()
    assert 10 < delay <= 15
    assert db.get(Submission, sub.id).status == SubmissionStatus.queued.value
    # exhaust the remaining attempts
    for expected_attempts in range(2, job.max_attempts + 1):
        job.run_after = queue.now() - timedelta(seconds=1)
        db.commit()
        assert run_once()
        db.expire_all()
        job = db.get(Job, job.id)
        assert job.attempts == expected_attempts
    assert job.status == JobStatus.failed.value
    sub = db.get(Submission, sub.id)
    assert sub.status == SubmissionStatus.failed.value and "evaluate failed" in sub.error
    # failed evaluations are not silently "completed": nothing was stored for the script
    assert _current_counts(db, sub.id) == {}

    # manual retry after the outage
    scripted({"evaluate_question": keyword_evaluator()})
    assert queue.retry_failed(db, job) is not None
    db.commit()
    drain()
    db.expire_all()
    sub = db.get(Submission, sub.id)
    assert sub.status in (SubmissionStatus.evaluated.value, SubmissionStatus.needs_review.value)
    assert set(_current_counts(db, sub.id).values()) == {1} and len(_current_counts(db, sub.id)) == 5


def test_double_enqueue_is_deduplicated(db):
    _, _, sub = _setup(db)
    assert queue.enqueue(db, sub, JobStage.preprocess.value) is not None
    assert queue.enqueue(db, sub, JobStage.preprocess.value) is None
    db.commit()
    assert db.scalar(select(func.count()).select_from(Job)) == 1


def test_expired_lease_is_reclaimed(db):
    _, _, sub = _setup(db)
    _start(db, sub)
    job = queue.claim_next(db, "worker-a")
    assert job is not None and job.locked_by == "worker-a"
    assert queue.claim_next(db, "worker-b") is None  # still leased
    job.lease_expires_at = queue.now() - timedelta(seconds=1)  # worker-a crashed
    db.commit()
    again = queue.claim_next(db, "worker-b")
    assert again is not None and again.id == job.id and again.locked_by == "worker-b" and again.attempts == 2


def test_paused_exam_is_not_processed(db):
    _, exam, sub = _setup(db)
    exam.processing_paused = True
    _start(db, sub)
    assert run_once() is False
    exam.processing_paused = False
    db.commit()
    assert run_once() is True


def test_reevaluation_never_duplicates_marks(db, scripted):
    scripted({"evaluate_question": keyword_evaluator()})
    _, exam, sub = _setup(db)
    _start(db, sub)
    drain()
    db.expire_all()
    first_total = db.get(Submission, sub.id).total_final
    for _ in range(2):
        queue.enqueue(db, db.get(Submission, sub.id), JobStage.evaluate.value, {"force": True})
        db.commit()
        drain()
    db.expire_all()
    counts = _current_counts(db, sub.id)
    assert len(counts) == 5 and set(counts.values()) == {1}
    assert db.get(Submission, sub.id).total_final == first_total
    total_rows = db.scalar(select(func.count()).select_from(QuestionEvaluation)
                           .where(QuestionEvaluation.submission_id == sub.id))
    assert total_rows == 15  # history is kept, but only one evaluation per question is current


def test_database_rejects_two_current_evaluations(db, scripted):
    scripted({"evaluate_question": keyword_evaluator()})
    _, _, sub = _setup(db)
    _start(db, sub)
    drain()
    qe = db.scalar(select(QuestionEvaluation).where(QuestionEvaluation.submission_id == sub.id))
    dup = QuestionEvaluation(submission_id=qe.submission_id, question_id=qe.question_id, is_current=True,
                             rubric_hash=qe.rubric_hash, provider="x", model="x", max_marks=qe.max_marks,
                             answer_state="correct_complete", ai_score=0, final_score=0)
    db.add(dup)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_approved_script_is_not_reevaluated(db, scripted):
    prov = scripted({"evaluate_question": keyword_evaluator()})
    t, _, sub = _setup(db)
    _start(db, sub)
    drain()
    from app.services.review import approve

    db.expire_all()
    sub = db.get(Submission, sub.id)
    approve(db, sub, t)
    db.commit()
    drain()
    n = len(prov.calls)
    queue.enqueue(db, sub, JobStage.evaluate.value)
    db.commit()
    drain()
    db.expire_all()
    assert len(prov.calls) == n
    assert db.get(Submission, sub.id).status == SubmissionStatus.approved.value


def test_lease_is_renewed_while_a_slow_job_runs(db, monkeypatch):
    """A local model can need longer than one lease; nobody else may pick the job up meanwhile."""
    _, _, sub = _setup(db)
    _start(db, sub)
    monkeypatch.setattr(worker.settings, "job_lease_seconds", 1)
    stolen = []

    def slow(session, job):
        time.sleep(1.8)
        stolen.append(queue.claim_next(db, "worker-b"))

    monkeypatch.setattr(worker.handlers, "execute", slow)
    assert run_once("worker-a")
    assert stolen == [None]
