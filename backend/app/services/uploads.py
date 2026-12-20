"""Answer-script uploads: single, multi-file and ZIP bulk uploads."""
from __future__ import annotations

import hashlib
import io
import re
import secrets
import zipfile
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import settings
from ..models import Exam, ExamEnrollment, Student, StoredFile, Submission, User
from ..pipeline.preprocess import quick_inspect
from ..storage import save_bytes

MAX_ZIP_ENTRIES = 500
MAX_ZIP_TOTAL = 4 * 1024 ** 3


@dataclass
class UploadOutcome:
    filename: str
    ok: bool
    submission_id: str | None = None
    student_roll: str | None = None
    message: str = ""
    flags: list[dict[str, Any]] = field(default_factory=list)


def expand_upload(name: str, data: bytes) -> list[tuple[str, bytes]]:
    if name.lower().endswith(".zip"):
        out = []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ValueError(f"ZIP has more than {MAX_ZIP_ENTRIES} files.")
            if sum(i.file_size for i in infos) > MAX_ZIP_TOTAL:
                raise ValueError("ZIP is too large when extracted.")
            for info in infos:
                base = info.filename.replace("\\", "/").split("/")[-1]
                if base.startswith(("._", ".")) or not base.lower().endswith(".pdf"):
                    continue
                if info.file_size > settings.max_upload_mb * 1024 ** 2:
                    raise ValueError(f"{base} exceeds {settings.max_upload_mb} MB.")
                out.append((base, zf.read(info)))
        return out
    return [(name, data)]


def new_anon_code(db: Session, exam_id: str) -> str:
    while True:
        code = "S-" + secrets.token_hex(3).upper()
        if not db.scalar(select(Submission.id).where(Submission.exam_id == exam_id, Submission.anon_code == code)):
            return code


def match_student(filename: str, roster: list[Student]) -> Student | None:
    stem = filename.rsplit(".", 1)[0].lower()
    tokens = set(re.split(r"[^a-z0-9]+", stem))
    hits = [s for s in roster if s.roll_number.lower() in tokens]
    if len(hits) != 1:
        hits = [s for s in roster if len(s.roll_number) >= 4 and s.roll_number.lower() in stem]
    return hits[0] if len(hits) == 1 else None


def roster_for(db: Session, exam: Exam) -> list[Student]:
    return list(db.scalars(select(Student).join(ExamEnrollment, ExamEnrollment.student_id == Student.id)
                           .where(ExamEnrollment.exam_id == exam.id)))


def ingest(db: Session, exam: Exam, files: list[tuple[str, bytes]], user: User) -> list[UploadOutcome]:
    roster = roster_for(db, exam)
    taken = {s for s in db.scalars(select(Submission.student_id).where(
        Submission.exam_id == exam.id, Submission.student_id.isnot(None)))}
    existing_hashes = {h: sid for h, sid in db.execute(
        select(StoredFile.sha256, Submission.id).join(Submission, Submission.file_id == StoredFile.id)
        .where(Submission.exam_id == exam.id)).all()}
    results: list[UploadOutcome] = []
    for name, data in files:
        try:
            entries = expand_upload(name, data)
        except (zipfile.BadZipFile, ValueError) as e:
            results.append(UploadOutcome(name, False, message=f"Could not read archive: {e}"))
            continue
        for fname, content in entries:
            if len(content) > settings.max_upload_mb * 1024 ** 2:
                results.append(UploadOutcome(fname, False, message=f"File exceeds {settings.max_upload_mb} MB."))
                continue
            digest = hashlib.sha256(content).hexdigest()
            if digest in existing_hashes:
                results.append(UploadOutcome(fname, False, message="Duplicate: this exact file was already uploaded.",
                                             submission_id=existing_hashes[digest]))
                continue
            info = quick_inspect(content)
            if not info["ok"]:
                results.append(UploadOutcome(fname, False, message=info["flag"]["message"]))
                continue
            stored = save_bytes(db, content, kind="script", original_name=fname, created_by=user.id)
            flags: list[dict[str, Any]] = []
            if settings.is_mock_provider and info.get("sample_has_text") is False:
                flags.append({"code": "scan_preview", "severity": "warning", "page": None,
                              "message": "No selectable text in the first pages. Use a typed PDF for offline scoring or enable OCR for scans."})
            student = match_student(fname, roster)
            if student and student.id in taken:
                flags.append({"code": "upload_student_duplicate", "severity": "warning", "page": None,
                              "message": f"{student.roll_number} already has a script; link this one manually."})
                student = None
            elif student is None:
                flags.append({"code": "upload_unmatched", "severity": "warning", "page": None,
                              "message": "No roster student matched the file name; link the student manually."})
            sub = Submission(exam_id=exam.id, student_id=student.id if student else None,
                             anon_code=new_anon_code(db, exam.id), file_id=stored.id, original_filename=fname,
                             page_count=info["page_count"], flags=flags, uploaded_by=user.id)
            db.add(sub)
            db.flush()
            if student:
                taken.add(student.id)
            existing_hashes[digest] = sub.id
            results.append(UploadOutcome(fname, True, sub.id, student.roll_number if student else None,
                                         "Uploaded", flags))
    audit(db, user_id=user.id, action="scripts.upload", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          uploaded=sum(1 for r in results if r.ok), rejected=sum(1 for r in results if not r.ok))
    return results
