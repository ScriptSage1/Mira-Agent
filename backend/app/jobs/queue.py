"""Database-backed job queue.

* One row per (script, stage) run. ``dedupe_key`` is unique while a job is queued or running, so
  the same stage can never be queued twice for a script (duplicate-evaluation guard #1; the
  partial unique index on current evaluations is guard #2).
* Workers claim jobs with a lease. A crashed worker's lease expires and the job is picked up again
  (resumable batches). Failed attempts are retried with exponential back-off; after
  ``max_attempts`` the job is marked failed and waits for a manual retry.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Exam, Job, JobLog, JobStatus, Submission, SubmissionStatus

log = logging.getLogger(__name__)

ACTIVE = (JobStatus.queued.value, JobStatus.running.value)


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def dedupe_key(submission_id: str, stage: str) -> str:
    return f"{submission_id}:{stage}"


def enqueue(db: Session, sub: Submission, stage: str, params: dict | None = None,
            delay_seconds: float = 0) -> Job | None:
    """Queue a stage for a script. Returns None if the same stage is already queued/running."""
    key = dedupe_key(sub.id, stage)
    existing = db.scalar(select(Job).where(Job.dedupe_key == key))
    if existing is not None:
        return None
    job = Job(exam_id=sub.exam_id, submission_id=sub.id, stage=stage, params=params or {},
              dedupe_key=key, max_attempts=settings.job_max_attempts,
              run_after=now() + timedelta(seconds=delay_seconds))
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        return None
    # approved/published scripts keep their status: post-approval work (the final annotated copy) must not
    # make them look unreviewed again
    if sub.status not in (SubmissionStatus.processing.value, SubmissionStatus.approved.value,
                          SubmissionStatus.published.value):
        sub.status = SubmissionStatus.queued.value
    log_job(db, job, f"queued {stage}")
    return job


def log_job(db: Session, job: Job, message: str, level: str = "info") -> None:
    db.add(JobLog(job_id=job.id, message=message[:2000], level=level))


def claim_next(db: Session, worker_id: str) -> Job | None:
    """Atomically claim the next runnable job (skipping paused exams)."""
    t = now()
    candidates = db.scalars(
        select(Job).join(Exam, Exam.id == Job.exam_id)
        .where(Exam.processing_paused.is_(False))
        .where(or_(
            and_(Job.status == JobStatus.queued.value, Job.run_after <= t),
            and_(Job.status == JobStatus.running.value, Job.lease_expires_at < t),  # crashed worker
        ))
        .order_by(Job.run_after, Job.created_at).limit(5)).all()
    for job in candidates:
        lease = t + timedelta(seconds=settings.job_lease_seconds)
        res = db.execute(
            update(Job).where(Job.id == job.id, Job.status == job.status,
                              or_(Job.locked_by.is_(None), Job.locked_by == job.locked_by))
            .values(status=JobStatus.running.value, locked_by=worker_id, lease_expires_at=lease,
                    attempts=Job.attempts + 1, started_at=t))
        if res.rowcount == 1:
            db.commit()
            db.refresh(job)
            return job
        db.rollback()
    return None


def complete(db: Session, job: Job, message: str = "done") -> None:
    job.status = JobStatus.succeeded.value
    job.finished_at = now()
    job.dedupe_key = None
    job.locked_by = None
    job.lease_expires_at = None
    job.last_error = None
    log_job(db, job, message)


def fail(db: Session, job: Job, error: str, *, retryable: bool, retry_after: float | None = None) -> bool:
    """Record a failure. Returns True if the job will be retried."""
    job.last_error = error[:2000]
    job.locked_by = None
    job.lease_expires_at = None
    if retryable and job.attempts < job.max_attempts:
        backoff = retry_after or min(600, 15 * (2 ** (job.attempts - 1)))
        job.status = JobStatus.queued.value
        job.run_after = now() + timedelta(seconds=backoff)
        log_job(db, job, f"attempt {job.attempts} failed: {error}; retrying in {int(backoff)}s", "warning")
        return True
    job.status = JobStatus.failed.value
    job.finished_at = now()
    job.dedupe_key = None
    log_job(db, job, f"failed after {job.attempts} attempt(s): {error}", "error")
    return False


def retry_failed(db: Session, job: Job) -> Job | None:
    """Manual retry of a failed job: queue the same stage again (fresh attempt budget)."""
    sub = db.get(Submission, job.submission_id)
    if sub is None:
        return None
    return enqueue(db, sub, job.stage, job.params)


def cancel_for_submission(db: Session, submission_id: str) -> int:
    rows = db.scalars(select(Job).where(Job.submission_id == submission_id, Job.status == JobStatus.queued.value)).all()
    for j in rows:
        j.status = JobStatus.cancelled.value
        j.dedupe_key = None
        j.finished_at = now()
    return len(rows)


def renew_lease(db: Session, job_id: str, worker_id: str) -> bool:
    """Extend the lease of a job this worker is still running. Returns False if it no longer holds it."""
    res = db.execute(update(Job).where(Job.id == job_id, Job.status == JobStatus.running.value,
                                       Job.locked_by == worker_id)
                     .values(lease_expires_at=now() + timedelta(seconds=settings.job_lease_seconds)))
    db.commit()
    return res.rowcount == 1
