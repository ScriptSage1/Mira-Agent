"""Data-retention and deletion controls."""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import settings
from ..models import AnnotatedDocument, Exam, PublishedResult, StoredFile, Submission
from ..storage import delete_file


def purge_exam_files(db: Session, exam: Exam, user_id: str | None, include_published: bool = False) -> int:
    """Delete stored answer scripts and annotated copies. Marks and audit history are kept.

    Published annotated PDFs are kept unless ``include_published`` is set.
    """
    keep: set[str] = set()
    if not include_published:
        keep = {fid for fid in db.scalars(select(PublishedResult.annotated_file_id).where(
            PublishedResult.exam_id == exam.id)) if fid}
    file_ids = set(db.scalars(select(Submission.file_id).where(Submission.exam_id == exam.id)))
    file_ids |= set(db.scalars(select(AnnotatedDocument.file_id).join(Submission).where(Submission.exam_id == exam.id)))
    n = 0
    for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids - keep))):
        if f.deleted_at is None:
            delete_file(f)
            n += 1
    cache = settings.data_dir / "cache" / "renders"
    if cache.exists():
        shutil.rmtree(cache, ignore_errors=True)
    audit(db, user_id=user_id, action="exam.purge_files", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          files_deleted=n, include_published=include_published)
    return n


def purge_expired(db: Session) -> int:
    """Purge files of published exams older than their retention period (run from cron / CLI)."""
    total = 0
    now = datetime.now(timezone.utc)
    for exam in db.scalars(select(Exam).where(Exam.published_at.isnot(None), Exam.retention_days > 0)):
        published = exam.published_at if exam.published_at.tzinfo else exam.published_at.replace(tzinfo=timezone.utc)
        if published + timedelta(days=exam.retention_days) < now:
            total += purge_exam_files(db, exam, None)
    return total
