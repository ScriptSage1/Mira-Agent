from __future__ import annotations

import csv
import io
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai.providers import get_provider
from ..audit import audit
from ..config import settings
from ..db import get_db
from ..models import (
    AuditLog,
    Exam,
    ExamEnrollment,
    Job,
    JobStatus,
    PublishedResult,
    Question,
    Role,
    RubricTemplate,
    Student,
    Submission,
    User,
)
from ..security import get_exam_for_teacher, hash_password, require_teacher
from ..services import choice, publication, qpaper, retention, scheme, scoring
from ..services import rubric as rubric_svc
from ..storage import delete_file, read_bytes, save_bytes
from .serializers import exam_out, question_out, student_out

router = APIRouter(prefix="/api", tags=["exams"])


@router.get("/dashboard/activity")
def recent_activity(user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    query = (select(AuditLog, Exam.name).join(Exam, Exam.id == AuditLog.exam_id)
             .order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(6))
    if user.role != Role.admin.value:
        query = query.where(Exam.owner_id == user.id)
    return [{"id": row.id, "at": row.created_at, "exam": name, "exam_id": row.exam_id,
             "action": row.action} for row, name in db.execute(query)]


class ExamIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    subject: str = ""
    course: str = ""
    semester: str = ""
    exam_date: Optional[date] = None
    max_marks: float = Field(ge=0, le=10000)
    instructions: str = ""
    mark_step: float = Field(default=0.5, gt=0, le=10)
    retention_days: int = Field(default=settings.default_retention_days, ge=0, le=3650)


def _exam_summary(db: Session, exam: Exam) -> dict[str, Any]:
    counts = dict(db.execute(select(Submission.status, func.count()).where(Submission.exam_id == exam.id)
                             .group_by(Submission.status)).all())
    jobs = dict(db.execute(select(Job.status, func.count()).where(Job.exam_id == exam.id)
                           .group_by(Job.status)).all())
    enrolled = db.scalar(select(func.count()).select_from(ExamEnrollment).where(ExamEnrollment.exam_id == exam.id))
    total = sum(counts.values())
    return {
        **exam_out(exam),
        "question_count": len(rubric_svc.leaf_questions(exam)),
        "stats": {
            "students": enrolled or 0,
            "uploaded": total,
            "pending": counts.get("uploaded", 0) + counts.get("queued", 0),
            "not_started": counts.get("uploaded", 0),
            "queued": counts.get("queued", 0),
            "processing": counts.get("processing", 0),
            "needs_attention": counts.get("needs_attention", 0),
            "evaluated": counts.get("evaluated", 0),
            "needs_review": counts.get("needs_review", 0),
            "approved": counts.get("approved", 0),
            "published": counts.get("published", 0),
            "failed": counts.get("failed", 0),
            "jobs_queued": jobs.get(JobStatus.queued.value, 0),
            "jobs_running": jobs.get(JobStatus.running.value, 0),
            "jobs_failed": jobs.get(JobStatus.failed.value, 0),
        },
    }


@router.get("/exams")
def list_exams(user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    q = select(Exam).order_by(Exam.created_at.desc())
    if user.role != Role.admin.value:
        q = q.where(Exam.owner_id == user.id)
    return [_exam_summary(db, e) for e in db.scalars(q)]


@router.post("/exams")
def create_exam(body: ExamIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = Exam(owner_id=user.id, **body.model_dump())
    db.add(exam)
    db.flush()
    audit(db, user_id=user.id, action="exam.create", entity_type="exam", entity_id=exam.id, exam_id=exam.id)
    db.commit()
    return _exam_summary(db, exam)


@router.get("/exams/{exam_id}")
def get_exam(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    rubric_svc.refresh_hashes(db, exam)
    stale = rubric_svc.stale_evaluations(db, exam)
    db.commit()
    out = _exam_summary(db, exam)
    out["questions"] = [question_out(q) for q in exam.questions]
    out["validation"] = rubric_svc.validate_exam(exam)
    out["stale_evaluations"] = len(stale)
    out["stale_scripts"] = len({s.submission_id for s in stale})
    return out


@router.put("/exams/{exam_id}")
def update_exam(exam_id: str, body: ExamIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    for k, v in body.model_dump().items():
        setattr(exam, k, v)
    audit(db, user_id=user.id, action="exam.update", entity_type="exam", entity_id=exam.id, exam_id=exam.id)
    db.commit()
    return _exam_summary(db, exam)


@router.delete("/exams/{exam_id}")
def delete_exam(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    retention.purge_exam_files(db, exam, user.id, include_published=True)
    _drop_file(db, exam.question_paper_file_id)
    _drop_file(db, exam.marking_scheme_file_id)
    audit(db, user_id=user.id, action="exam.delete", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          name=exam.name)
    db.delete(exam)
    db.commit()
    return {"ok": True}


def _drop_file(db: Session, file_id: str | None) -> None:
    """Delete the bytes of a question paper or marking scheme that is being replaced or removed."""
    from ..models import StoredFile

    f = db.get(StoredFile, file_id) if file_id else None
    if f is not None and f.deleted_at is None:
        delete_file(f)


@router.patch("/exams/{exam_id}/processing")
def set_processing(exam_id: str, body: dict, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    exam.processing_paused = bool(body.get("paused"))
    audit(db, user_id=user.id, action="exam.pause" if exam.processing_paused else "exam.resume",
          entity_type="exam", entity_id=exam.id, exam_id=exam.id)
    db.commit()
    return {"processing_paused": exam.processing_paused}


# ---------------------------------------------------------------- question paper


async def _read_document(files: list[UploadFile]) -> tuple[bytes, str, int]:
    """Uploaded PDFs, photos or scans (one per page, in order) as one PDF plus its text layer."""
    if not files:
        raise HTTPException(422, "Choose a file.")
    if len(files) > 30:
        raise HTTPException(413, "Upload at most 30 files at once.")
    parts: list[bytes] = []
    size = 0
    for f in files:
        raw = await f.read()
        size += len(raw)
        if size > settings.max_upload_mb * 1024 ** 2:
            raise HTTPException(413, f"Files exceed {settings.max_upload_mb} MB.")
        try:
            parts.append(qpaper.as_pdf(raw))
        except ValueError as e:
            raise HTTPException(415, f"{f.filename or 'File'}: {e}")
    try:
        data = qpaper.join_pdfs(parts)
    except Exception:
        raise HTTPException(422, "The file could not be opened.")
    try:
        text, pages, _ = qpaper.extract_text(data)
    except Exception:
        raise HTTPException(422, "The file could not be opened.")
    return data, text, pages


@router.post("/exams/{exam_id}/question-paper")
async def upload_question_paper(exam_id: str, file: list[UploadFile] = File(...), user: User = Depends(require_teacher),
                                db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    data, text, pages = await _read_document(file)
    stored = save_bytes(db, data, kind="question_paper", original_name=file[0].filename or "question_paper.pdf",
                        created_by=user.id)
    _drop_file(db, exam.question_paper_file_id)
    exam.question_paper_file_id = stored.id
    exam.question_paper_text = text
    audit(db, user_id=user.id, action="exam.question_paper", entity_type="exam", entity_id=exam.id, exam_id=exam.id)
    db.commit()
    return {"pages": pages, "has_text": bool(text)}


@router.get("/exams/{exam_id}/question-paper")
def get_question_paper(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    if not exam.question_paper_file_id:
        raise HTTPException(404, "No question paper uploaded.")
    from ..models import StoredFile

    f = db.get(StoredFile, exam.question_paper_file_id)
    return Response(read_bytes(f), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="question_paper.pdf"',
                             "Cache-Control": "private, no-store"})


@router.post("/exams/{exam_id}/question-paper/extract")
def extract_questions(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    """Return draft questions for the teacher to review; nothing is saved."""
    exam = get_exam_for_teacher(db, exam_id, user)
    if not exam.question_paper_file_id:
        raise HTTPException(404, "Upload a question paper first.")
    from ..models import StoredFile

    data = read_bytes(db.get(StoredFile, exam.question_paper_file_id))
    return qpaper.extract_questions(data, get_provider())


# ---------------------------------------------------------------- marking scheme


@router.post("/exams/{exam_id}/marking-scheme")
async def upload_marking_scheme(exam_id: str, file: list[UploadFile] = File(...), user: User = Depends(require_teacher),
                                db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    data, text, pages = await _read_document(file)
    stored = save_bytes(db, data, kind="marking_scheme", original_name=file[0].filename or "marking_scheme.pdf",
                        created_by=user.id)
    _drop_file(db, exam.marking_scheme_file_id)
    exam.marking_scheme_file_id = stored.id
    audit(db, user_id=user.id, action="exam.marking_scheme", entity_type="exam", entity_id=exam.id, exam_id=exam.id)
    db.commit()
    return {"pages": pages, "has_text": bool(text)}


@router.get("/exams/{exam_id}/marking-scheme")
def get_marking_scheme(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    if not exam.marking_scheme_file_id:
        raise HTTPException(404, "No marking scheme uploaded.")
    from ..models import StoredFile

    f = db.get(StoredFile, exam.marking_scheme_file_id)
    return Response(read_bytes(f), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="marking_scheme.pdf"',
                             "Cache-Control": "private, no-store"})


@router.post("/exams/{exam_id}/marking-scheme/extract")
def extract_marking_scheme(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    """Return draft rubrics for the teacher to review; nothing is saved."""
    exam = get_exam_for_teacher(db, exam_id, user)
    if not exam.marking_scheme_file_id:
        raise HTTPException(404, "Upload a marking scheme first.")
    from ..models import StoredFile

    data = read_bytes(db.get(StoredFile, exam.marking_scheme_file_id))
    return scheme.extract_scheme(data, get_provider(), exam)


class BulkRubricIn(BaseModel):
    rubrics: list[dict[str, Any]]
    append_instructions: str = ""


@router.post("/exams/{exam_id}/rubrics/bulk")
def bulk_save_rubrics(exam_id: str, body: BulkRubricIn, user: User = Depends(require_teacher),
                      db: Session = Depends(get_db)):
    """Apply reviewed drafts: [{question_id, criteria}]. Each replaces that part's criteria (penalties kept)."""
    exam = get_exam_for_teacher(db, exam_id, user)
    parents = {q.parent_id for q in exam.questions if q.parent_id}
    saved = 0
    for r in body.rubrics:
        q = _question(db, exam, str(r.get("question_id", "")))
        if q.id in parents:
            raise HTTPException(422, f"Question {q.number} has sub-questions; rubrics belong to its parts.")
        penalties = [{"id": p.id, "description": p.description, "marks": p.marks} for p in q.penalties]
        rubric_svc.replace_rubric(db, q, list(r.get("criteria") or []), penalties)
        saved += 1
    note = body.append_instructions.strip()
    if note and note not in (exam.instructions or ""):
        exam.instructions = f"{exam.instructions.rstrip()}\n{note}".strip()
    db.flush()
    for q in exam.questions:
        db.refresh(q)
    rubric_svc.refresh_hashes(db, exam)
    audit(db, user_id=user.id, action="rubric.bulk_update", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          questions=saved, instructions_appended=bool(note))
    db.commit()
    return {"saved": saved, "validation": rubric_svc.validate_exam(exam)}


class ChoiceRulesIn(BaseModel):
    answer_count: Optional[int] = Field(default=None, ge=1, le=100)
    choice_groups: list[list[str]] = []


@router.put("/exams/{exam_id}/choice-rules")
def set_choice_rules(exam_id: str, body: ChoiceRulesIn, user: User = Depends(require_teacher),
                     db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    choice.set_rules(exam, body.answer_count, body.choice_groups)
    db.flush()
    for sub in db.scalars(select(Submission).where(Submission.exam_id == exam.id)):
        scoring.recompute_totals(db, sub)
    audit(db, user_id=user.id, action="exam.choice_rules", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          answer_count=exam.answer_count, groups=choice.groups(exam))
    db.commit()
    return {"validation": rubric_svc.validate_exam(exam)}


# ---------------------------------------------------------------- questions


class QuestionIn(BaseModel):
    number: str = Field(min_length=1, max_length=32)
    text: str = ""
    max_marks: float = Field(ge=0, le=1000)
    question_type: str = "descriptive"
    instructions: str = ""
    parent_id: Optional[str] = None


def _check_type(t: str) -> None:
    if t not in rubric_svc.QUESTION_TYPES:
        raise HTTPException(422, f"Question type must be one of {', '.join(rubric_svc.QUESTION_TYPES)}.")


def _renumber(exam: Exam) -> None:
    ordered = sorted(exam.questions, key=lambda q: q.order_index)
    for i, q in enumerate(ordered):
        q.order_index = i


@router.post("/exams/{exam_id}/questions")
def create_question(exam_id: str, body: QuestionIn, user: User = Depends(require_teacher),
                    db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    _check_type(body.question_type)
    if body.parent_id and not any(q.id == body.parent_id for q in exam.questions):
        raise HTTPException(422, "Parent question not found.")
    if any(q.number.strip().lower() == body.number.strip().lower() for q in exam.questions):
        raise HTTPException(409, f"Question {body.number} already exists.")
    order = max((q.order_index for q in exam.questions), default=-1) + 1
    if body.parent_id:  # place sub-question right after its parent's last child
        siblings = [q.order_index for q in exam.questions if q.parent_id == body.parent_id or q.id == body.parent_id]
        order = max(siblings) + 0.5  # type: ignore[assignment]
    q = Question(exam_id=exam.id, order_index=order, **body.model_dump())
    exam.questions.append(q)
    db.flush()
    _renumber(exam)
    audit(db, user_id=user.id, action="question.create", entity_type="question", entity_id=q.id, exam_id=exam.id)
    db.commit()
    return question_out(q)


@router.post("/exams/{exam_id}/questions/bulk")
def bulk_create_questions(exam_id: str, body: dict, user: User = Depends(require_teacher),
                          db: Session = Depends(get_db)):
    """Create questions from reviewed drafts: [{number, parent_number, text, max_marks, question_type}].

    A part whose main question is neither on the exam nor in the drafts gets that main question
    created for it (its marks are the sum of its parts). Parts are kept directly under their main
    question. Optional ``answer_count`` / ``choice_groups`` set the exam's answering rules.
    """
    exam = get_exam_for_teacher(db, exam_id, user)
    drafts = [d for d in (body.get("questions") or []) if str(d.get("number", "")).strip()]
    for d in drafts:
        _check_type(d.get("question_type") or "descriptive")
    existing = {q.number.strip().lower(): q for q in exam.questions}
    draft_nums = {str(d["number"]).strip().lower() for d in drafts}
    parent_of = {str(d["number"]).strip().lower(): str(d.get("parent_number") or "").strip() for d in drafts}
    part_marks: dict[str, float] = {}
    for d in drafts:
        pn = str(d.get("parent_number") or "").strip().lower()
        if pn:
            part_marks[pn] = part_marks.get(pn, 0.0) + float(d.get("max_marks") or 0)
    order = max((q.order_index for q in exam.questions), default=-1) + 1
    created = 0

    def add(num: str, text: str, marks: float, qt: str, parent: Question | None) -> Question:
        nonlocal order, created
        q = Question(exam_id=exam.id, number=num, text=text, order_index=order, max_marks=marks, question_type=qt,
                     parent_id=parent.id if parent else None)
        exam.questions.append(q)
        db.flush()
        existing[num.lower()] = q
        order += 1
        created += 1
        return q

    for d in drafts:
        num = str(d["number"]).strip()
        if num.lower() in existing:
            continue
        pn = parent_of[num.lower()]
        parent = existing.get(pn.lower()) if pn else None
        if pn and parent is None and pn.lower() not in draft_nums:
            parent = add(pn, "", part_marks.get(pn.lower(), 0.0), "descriptive", None)
        marks = float(d.get("max_marks") or 0) or part_marks.get(num.lower(), 0.0)
        add(num, str(d.get("text", "")), marks, d.get("question_type") or "descriptive", parent)
    # A main question drafted after its parts: link the parts to it now.
    for num, pn in parent_of.items():
        q, parent = existing.get(num), existing.get(pn.lower()) if pn else None
        if q is not None and parent is not None and q.parent_id is None and q.id != parent.id:
            q.parent_id = parent.id
    _resequence(exam)
    if "answer_count" in body or "choice_groups" in body:
        choice.set_rules(exam, body.get("answer_count"), body.get("choice_groups") or [])
    audit(db, user_id=user.id, action="question.bulk_create", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          created=created, answer_count=exam.answer_count, groups=choice.groups(exam))
    db.commit()
    return {"created": created}


def _resequence(exam: Exam) -> None:
    """Main questions keep their order; each one's parts follow it directly."""
    ordered = sorted(exam.questions, key=lambda q: q.order_index)
    ids = {q.id for q in ordered}
    children: dict[str, list[Question]] = {}
    mains: list[Question] = []
    for q in ordered:
        if q.parent_id and q.parent_id in ids:
            children.setdefault(q.parent_id, []).append(q)
        else:
            mains.append(q)
    out: list[Question] = []

    def walk(q: Question) -> None:
        out.append(q)
        for c in children.get(q.id, []):
            walk(c)

    for m in mains:
        walk(m)
    for i, q in enumerate(out):
        q.order_index = i


def _question(db: Session, exam: Exam, qid: str) -> Question:
    q = db.get(Question, qid)
    if not q or q.exam_id != exam.id:
        raise HTTPException(404, "Question not found.")
    return q


@router.put("/exams/{exam_id}/questions/{qid}")
def update_question(exam_id: str, qid: str, body: QuestionIn, user: User = Depends(require_teacher),
                    db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    q = _question(db, exam, qid)
    _check_type(body.question_type)
    if body.parent_id == q.id:
        raise HTTPException(422, "A question cannot be its own parent.")
    if any(o.id != q.id and o.number.strip().lower() == body.number.strip().lower() for o in exam.questions):
        raise HTTPException(409, f"Question {body.number} already exists.")
    for k, v in body.model_dump().items():
        setattr(q, k, v)
    audit(db, user_id=user.id, action="question.update", entity_type="question", entity_id=q.id, exam_id=exam.id)
    db.commit()
    return question_out(q)


@router.delete("/exams/{exam_id}/questions/{qid}")
def delete_question(exam_id: str, qid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    q = _question(db, exam, qid)
    exam.questions.remove(q)
    db.delete(q)
    db.flush()
    _renumber(exam)
    audit(db, user_id=user.id, action="question.delete", entity_type="question", entity_id=qid, exam_id=exam.id,
          number=q.number)
    db.commit()
    return {"ok": True}


@router.post("/exams/{exam_id}/questions/reorder")
def reorder_questions(exam_id: str, body: dict, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    ids: list[str] = body.get("ids") or []
    by_id = {q.id: q for q in exam.questions}
    if set(ids) != set(by_id):
        raise HTTPException(422, "Send every question id exactly once.")
    for i, qid in enumerate(ids):
        by_id[qid].order_index = i
    db.commit()
    return {"ok": True}


class RubricIn(BaseModel):
    criteria: list[dict[str, Any]]
    penalties: list[dict[str, Any]] = []


@router.put("/exams/{exam_id}/questions/{qid}/rubric")
def save_rubric(exam_id: str, qid: str, body: RubricIn, user: User = Depends(require_teacher),
                db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    q = _question(db, exam, qid)
    if any(o.parent_id == q.id for o in exam.questions):
        raise HTTPException(422, "Rubrics belong to sub-questions; this question has sub-questions.")
    old_hash = q.rubric_hash
    rubric_svc.replace_rubric(db, q, body.criteria, body.penalties)
    db.flush()
    db.refresh(q)
    q.rubric_hash = rubric_svc.rubric_hash(q, exam)
    result = rubric_svc.validate_question(q, exam)
    audit(db, user_id=user.id, action="rubric.update", entity_type="question", entity_id=q.id, exam_id=exam.id,
          criteria=len(q.criteria), changed=old_hash != q.rubric_hash)
    db.commit()
    return {"question": question_out(q), "validation": result}


@router.get("/exams/{exam_id}/validation")
def validate(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    return rubric_svc.validate_exam(get_exam_for_teacher(db, exam_id, user))


# ---------------------------------------------------------------- rubric templates


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    question_id: str


@router.get("/rubric-templates")
def list_templates(user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    rows = db.scalars(select(RubricTemplate).where(RubricTemplate.owner_id == user.id)
                      .order_by(RubricTemplate.created_at.desc()))
    return [{"id": t.id, "name": t.name, "description": t.description, "question_type": t.question_type,
             "criteria": t.criteria, "penalties": t.penalties,
             "total_marks": sum(float(c.get("max_marks", 0)) for c in t.criteria)} for t in rows]


@router.post("/rubric-templates")
def create_template(body: TemplateIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    q = db.get(Question, body.question_id)
    if not q:
        raise HTTPException(404, "Question not found.")
    get_exam_for_teacher(db, q.exam_id, user)
    crit, pens = rubric_svc.rubric_as_template(q)
    if not crit:
        raise HTTPException(422, "This question has no criteria to save.")
    t = RubricTemplate(owner_id=user.id, name=body.name, description=body.description,
                       question_type=q.question_type, criteria=crit, penalties=pens)
    db.add(t)
    db.commit()
    return {"id": t.id}


@router.delete("/rubric-templates/{tid}")
def delete_template(tid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    t = db.get(RubricTemplate, tid)
    if not t or t.owner_id != user.id:
        raise HTTPException(404, "Template not found.")
    db.delete(t)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- roster


@router.get("/exams/{exam_id}/students")
def list_roster(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    rows = db.scalars(select(Student).join(ExamEnrollment, ExamEnrollment.student_id == Student.id)
                      .where(ExamEnrollment.exam_id == exam.id).order_by(Student.roll_number))
    return [student_out(s) for s in rows]


@router.post("/exams/{exam_id}/students/import")
async def import_roster(exam_id: str, file: UploadFile = File(...), user: User = Depends(require_teacher),
                        db: Session = Depends(get_db)):
    """CSV with columns: roll_number, name, email[, program][, password]. Creates student accounts when an email
    and password are given."""
    exam = get_exam_for_teacher(db, exam_id, user)
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames or "roll_number" not in [f.strip().lower() for f in reader.fieldnames]:
        raise HTTPException(422, "CSV needs a header row with at least: roll_number, name")
    added, created_accounts, errors = 0, 0, []
    enrolled = set(db.scalars(select(ExamEnrollment.student_id).where(ExamEnrollment.exam_id == exam.id)))
    for i, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        roll = row.get("roll_number", "")
        if not roll:
            errors.append(f"Row {i}: missing roll_number.")
            continue
        st = db.scalar(select(Student).where(Student.roll_number == roll))
        if st is None:
            st = Student(roll_number=roll, name=row.get("name") or roll, email=row.get("email") or None,
                         program=row.get("program") or None)
            db.add(st)
            db.flush()
        if row.get("email") and row.get("password") and st.user_id is None:
            if db.scalar(select(User).where(func.lower(User.email) == row["email"].lower())):
                errors.append(f"Row {i}: an account with {row['email']} already exists.")
            elif len(row["password"]) < 8:
                errors.append(f"Row {i}: password must be at least 8 characters.")
            else:
                u = User(email=row["email"].lower(), name=st.name, role=Role.student.value,
                         password_hash=hash_password(row["password"]))
                db.add(u)
                db.flush()
                st.user_id = u.id
                created_accounts += 1
        if st.id not in enrolled:
            db.add(ExamEnrollment(exam_id=exam.id, student_id=st.id))
            enrolled.add(st.id)
            added += 1
    audit(db, user_id=user.id, action="roster.import", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          added=added, accounts=created_accounts)
    db.commit()
    return {"enrolled": added, "accounts_created": created_accounts, "errors": errors}


class StudentIn(BaseModel):
    roll_number: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    email: Optional[str] = None
    password: Optional[str] = None


@router.post("/exams/{exam_id}/students")
def add_student(exam_id: str, body: StudentIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    st = db.scalar(select(Student).where(Student.roll_number == body.roll_number.strip()))
    if st is None:
        st = Student(roll_number=body.roll_number.strip(), name=body.name.strip(), email=body.email or None)
        db.add(st)
        db.flush()
    if body.email and body.password and st.user_id is None:
        if len(body.password) < 8:
            raise HTTPException(422, "Password must be at least 8 characters.")
        if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
            raise HTTPException(409, "An account with this email already exists.")
        u = User(email=body.email.lower(), name=st.name, role=Role.student.value,
                 password_hash=hash_password(body.password))
        db.add(u)
        db.flush()
        st.user_id = u.id
    if not db.get(ExamEnrollment, (exam.id, st.id)):
        db.add(ExamEnrollment(exam_id=exam.id, student_id=st.id))
    db.commit()
    return student_out(st)


@router.delete("/exams/{exam_id}/students/{student_id}")
def remove_student(exam_id: str, student_id: str, user: User = Depends(require_teacher),
                   db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    e = db.get(ExamEnrollment, (exam.id, student_id))
    if e:
        db.delete(e)
        db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- publication & retention


def _csv_cell(value: str) -> str:
    # Prevent spreadsheet applications interpreting roster values as formulas.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


@router.get("/exams/{exam_id}/marks.csv")
def export_marks(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    query = (select(PublishedResult, Student).join(Student, Student.id == PublishedResult.student_id)
             .where(PublishedResult.exam_id == exam.id, PublishedResult.withdrawn.is_(False))
             .order_by(Student.roll_number, PublishedResult.published_at))
    rows = []
    columns = {}
    for result, student in db.execute(query):
        marks = publication.question_totals(exam, result.snapshot["questions"])
        scores = {m["number"]: m["score"] if m["counted"] else "N/A" for m in marks}
        columns.update(dict.fromkeys(scores))
        rows.append((student.roll_number, student.name, scores, result.total))
    if not rows:
        raise HTTPException(404, "No published results.")
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(["Roll number", "Student", *("Q" + n for n in columns), "Total"])
    for roll, name, scores, total in rows:
        writer.writerow([_csv_cell(roll), _csv_cell(name), *(scores.get(n, "N/A") for n in columns),
                         total])
    return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="marks-{exam.id}.csv"',
                             "Cache-Control": "private, no-store"})


@router.post("/exams/{exam_id}/publish")
def publish(exam_id: str, body: dict | None = None, user: User = Depends(require_teacher),
            db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    result = publication.publish(db, exam, user, (body or {}).get("submission_ids"))
    db.commit()
    return result


@router.post("/exams/{exam_id}/unpublish")
def unpublish(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    n = publication.unpublish(db, exam, user)
    db.commit()
    return {"withdrawn": n}


@router.post("/exams/{exam_id}/purge-files")
def purge_files(exam_id: str, body: dict | None = None, user: User = Depends(require_teacher),
                db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    n = retention.purge_exam_files(db, exam, user.id, include_published=bool((body or {}).get("include_published")))
    db.commit()
    return {"files_deleted": n}


@router.get("/exams/{exam_id}/audit")
def exam_audit(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    from ..models import AuditLog

    exam = get_exam_for_teacher(db, exam_id, user)
    rows = db.scalars(select(AuditLog).where(AuditLog.exam_id == exam.id).order_by(AuditLog.id.desc()).limit(300))
    names = {u.id: u.name for u in db.scalars(select(User))}
    return [{"id": r.id, "at": r.created_at.isoformat(), "user": names.get(r.user_id or "", "system"),
             "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id, "details": r.details}
            for r in rows]
