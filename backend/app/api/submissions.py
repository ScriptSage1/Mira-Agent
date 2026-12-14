from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..ai.providers import get_provider
from ..audit import audit
from ..config import settings
from ..db import get_db
from ..jobs import queue
from ..models import (
    AnnotatedDocument,
    Annotation,
    EvaluationRun,
    ExamEnrollment,
    Job,
    JobLog,
    JobStage,
    JobStatus,
    Page,
    QuestionAssignment,
    Segment,
    StoredFile,
    Submission,
    SubmissionStatus,
    User,
)
from ..pipeline.render import render_page_png_cached
from ..security import get_exam_for_teacher, get_submission_for_teacher, require_teacher
from ..services import evaluation as eval_svc
from ..services import review as review_svc
from ..services import rubric as rubric_svc
from ..services import uploads as upload_svc
from ..storage import read_bytes
from .serializers import job_out, submission_out

router = APIRouter(prefix="/api", tags=["scripts"])

NOT_STARTED = (SubmissionStatus.uploaded.value,)


@router.post("/exams/{exam_id}/submissions")
async def upload_scripts(exam_id: str, files: list[UploadFile] = File(...), user: User = Depends(require_teacher),
                         db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    if len(files) > 300:
        raise HTTPException(413, "Upload at most 300 files per request (use a ZIP for more).")
    payload: list[tuple[str, bytes]] = []
    limit = settings.max_upload_mb * 1024 ** 2
    for f in files:
        name = f.filename or "script.pdf"
        if not name.lower().endswith((".pdf", ".zip")):
            payload.append((name, b""))
            continue
        data = await f.read(limit * 8 if name.lower().endswith(".zip") else limit + 1)
        payload.append((name, data))
    results = []
    good = [(n, d) for n, d in payload if d]
    for n, d in payload:
        if not d:
            results.append({"filename": n, "ok": False, "message": "Only PDF or ZIP files are accepted."})
    for r in upload_svc.ingest(db, exam, good, user):
        results.append(vars(r))
    db.commit()
    return {"results": results, "uploaded": sum(1 for r in results if r["ok"])}


@router.get("/exams/{exam_id}/submissions")
def list_scripts(exam_id: str, status: Optional[str] = None, q: Optional[str] = None,
                 calibration: Optional[bool] = None, user: User = Depends(require_teacher),
                 db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    stmt = select(Submission).where(Submission.exam_id == exam.id).order_by(Submission.created_at)
    if status:
        stmt = stmt.where(Submission.status.in_(status.split(",")))
    if calibration is not None:
        stmt = stmt.where(Submission.is_calibration.is_(calibration))
    rows = list(db.scalars(stmt))
    if q:
        ql = q.lower()
        rows = [s for s in rows if ql in s.original_filename.lower() or ql in s.anon_code.lower() or
                (s.student and (ql in s.student.roll_number.lower() or ql in s.student.name.lower()))]
    stale_subs = {qe.submission_id for qe in rubric_svc.stale_evaluations(db, exam)}
    out = []
    for s in rows:
        d = submission_out(s)
        d["stale"] = s.id in stale_subs
        out.append(d)
    return out


def _sub(db: Session, sid: str, user: User) -> Submission:
    return get_submission_for_teacher(db, sid, user)


@router.get("/submissions/{sid}")
def get_script(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    pages = db.scalars(select(Page).where(Page.submission_id == sub.id).order_by(Page.index))
    jobs = db.scalars(select(Job).where(Job.submission_id == sub.id).order_by(Job.created_at.desc()).limit(20))
    out = submission_out(sub)
    out["pages"] = [{"index": p.index, "width": p.width, "height": p.height, "rotation_correction": p.rotation_correction,
                     "text_source": p.text_source, "is_blank": p.is_blank, "excluded": p.excluded,
                     "quality": p.quality} for p in pages]
    out["jobs"] = [job_out(j) for j in jobs]
    return out


class ScriptPatch(BaseModel):
    student_id: Optional[str] = None
    unlink_student: bool = False
    is_calibration: Optional[bool] = None


@router.patch("/submissions/{sid}")
def patch_script(sid: str, body: ScriptPatch, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    if body.unlink_student or body.student_id:
        if sub.status == SubmissionStatus.published.value:
            raise HTTPException(409, "Unpublish the result before changing the student link.")
        new_id = None if body.unlink_student else body.student_id
        if new_id and not db.get(ExamEnrollment, (sub.exam_id, new_id)):
            raise HTTPException(422, "That student is not on this examination's roster.")
        old = sub.student_id
        sub.student_id = new_id
        sub.flags = [f for f in (sub.flags or []) if f.get("code") not in ("upload_unmatched", "upload_student_duplicate")]
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "That student already has a script in this examination.")
        audit(db, user_id=user.id, action="submission.link_student", entity_type="submission", entity_id=sub.id,
              exam_id=sub.exam_id, old=old, new=new_id)
    if body.is_calibration is not None:
        sub.is_calibration = body.is_calibration
    db.commit()
    return submission_out(sub)


@router.delete("/submissions/{sid}")
def delete_script(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    if sub.status == SubmissionStatus.published.value:
        raise HTTPException(409, "Published scripts cannot be deleted; unpublish first.")
    from ..storage import delete_file

    queue.cancel_for_submission(db, sub.id)
    if db.scalar(select(Job).where(Job.submission_id == sub.id, Job.status == JobStatus.running.value)):
        raise HTTPException(409, "The script is being processed; try again in a moment.")
    delete_file(sub.file)
    # Annotated copies carry the student's answers too.
    for ad in db.scalars(select(AnnotatedDocument).where(AnnotatedDocument.submission_id == sub.id)):
        f = db.get(StoredFile, ad.file_id)
        if f is not None and f.deleted_at is None:
            delete_file(f)
    audit(db, user_id=user.id, action="submission.delete", entity_type="submission", entity_id=sub.id,
          exam_id=sub.exam_id, filename=sub.original_filename)
    db.delete(sub)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- pipeline control


class StartIn(BaseModel):
    submission_ids: Optional[list[str]] = None
    calibration: bool = False


@router.post("/exams/{exam_id}/evaluate")
def start_evaluation(exam_id: str, body: StartIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    """Queue scripts that have not been processed yet (or the given subset, e.g. a calibration sample)."""
    exam = get_exam_for_teacher(db, exam_id, user)
    validation = rubric_svc.validate_exam(exam)
    if not validation["ready"]:
        raise HTTPException(409, "Fix the rubric problems shown on the setup page before evaluating.")
    stmt = select(Submission).where(Submission.exam_id == exam.id)
    if body.submission_ids:
        stmt = stmt.where(Submission.id.in_(body.submission_ids))
    else:
        stmt = stmt.where(Submission.status.in_(NOT_STARTED))
    subs = list(db.scalars(stmt))
    provider = get_provider()
    run = EvaluationRun(exam_id=exam.id, kind="calibration" if body.calibration else "full", provider=provider.name,
                        model=provider.model, is_mock=provider.is_mock, created_by=user.id,
                        submission_count=len(subs))
    db.add(run)
    db.flush()
    queued, skipped = 0, 0
    for s in subs:
        if s.status not in NOT_STARTED and s.status not in (SubmissionStatus.failed.value,):
            skipped += 1
            continue
        if body.calibration:
            s.is_calibration = True
        if queue.enqueue(db, s, JobStage.preprocess.value, {"run_id": run.id}):
            queued += 1
        else:
            skipped += 1
    audit(db, user_id=user.id, action="exam.evaluate", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          kind=run.kind, queued=queued, demo=provider.is_mock)
    db.commit()
    return {"queued": queued, "skipped": skipped, "run_id": run.id, "demo_mode": provider.is_mock}


@router.post("/exams/{exam_id}/reevaluate-stale")
def reevaluate_stale(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    """Controlled re-evaluation after a rubric change: only affected questions of affected scripts."""
    exam = get_exam_for_teacher(db, exam_id, user)
    rubric_svc.refresh_hashes(db, exam)
    stale = rubric_svc.stale_evaluations(db, exam)
    by_sub: dict[str, set[str]] = {}
    for qe in stale:
        by_sub.setdefault(qe.submission_id, set()).add(qe.question_id)
    provider = get_provider()
    run = EvaluationRun(exam_id=exam.id, kind="reevaluation", provider=provider.name, model=provider.model,
                        is_mock=provider.is_mock, created_by=user.id, submission_count=len(by_sub))
    db.add(run)
    db.flush()
    n = 0
    for sid, qids in by_sub.items():
        sub = db.get(Submission, sid)
        if sub is None or sub.status == SubmissionStatus.published.value:
            continue
        review_svc.reprocess(db, sub, user, JobStage.evaluate.value, sorted(qids), run.id)
        n += 1
    db.commit()
    return {"scripts": n, "evaluations": len(stale)}


class ReprocessIn(BaseModel):
    stage: str = JobStage.preprocess.value
    question_ids: Optional[list[str]] = None


@router.post("/submissions/{sid}/reprocess")
def reprocess(sid: str, body: ReprocessIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    review_svc.reprocess(db, sub, user, body.stage, body.question_ids)
    db.commit()
    return submission_out(sub)


@router.post("/submissions/{sid}/acknowledge")
def acknowledge(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    """Teacher reviewed the document problems and wants to continue with the readable content."""
    sub = _sub(db, sid, user)
    if sub.status != SubmissionStatus.needs_attention.value:
        raise HTTPException(409, "This script does not need attention.")
    has_content = db.scalar(select(func.count()).select_from(Segment).where(
        Segment.submission_id == sub.id, Segment.text != ""))
    if not has_content:
        raise HTTPException(409, "No readable content: replace the file, configure OCR, or grade manually.")
    sub.attention_acknowledged = True
    sub.flags = [dict(f, severity="warning") if f.get("severity") == "blocking" else f for f in (sub.flags or [])]
    queue.enqueue(db, sub, JobStage.identify.value, {"force": True})
    audit(db, user_id=user.id, action="submission.acknowledge", entity_type="submission", entity_id=sub.id,
          exam_id=sub.exam_id)
    db.commit()
    return submission_out(sub)


@router.post("/submissions/{sid}/manual-grading")
def manual_grading(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    if sub.status in (SubmissionStatus.approved.value, SubmissionStatus.published.value):
        raise HTTPException(409, "Reopen the script first.")
    queue.cancel_for_submission(db, sub.id)
    eval_svc.manual_grading_placeholders(db, sub, user.id)
    sub.status = SubmissionStatus.needs_review.value
    audit(db, user_id=user.id, action="submission.manual_grading", entity_type="submission", entity_id=sub.id,
          exam_id=sub.exam_id)
    db.commit()
    return submission_out(sub)


# ---------------------------------------------------------------- jobs


@router.get("/exams/{exam_id}/jobs")
def list_jobs(exam_id: str, status: Optional[str] = None, limit: int = Query(200, le=1000),
              user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    stmt = select(Job).where(Job.exam_id == exam.id).order_by(Job.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(Job.status.in_(status.split(",")))
    codes = dict(db.execute(select(Submission.id, Submission.anon_code).where(Submission.exam_id == exam.id)).all())
    out = []
    for j in db.scalars(stmt):
        d = job_out(j)
        d["anon_code"] = codes.get(j.submission_id)
        out.append(d)
    return out


@router.get("/jobs/{job_id}/logs")
def job_logs(job_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    get_exam_for_teacher(db, job.exam_id, user)
    return [{"at": l.created_at.isoformat(), "level": l.level, "message": l.message}
            for l in db.scalars(select(JobLog).where(JobLog.job_id == job.id).order_by(JobLog.id))]


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    get_exam_for_teacher(db, job.exam_id, user)
    if job.status != JobStatus.failed.value:
        raise HTTPException(409, "Only failed jobs can be retried.")
    new = queue.retry_failed(db, job)
    if new is None:
        raise HTTPException(409, "This stage is already queued for the script.")
    sub = db.get(Submission, job.submission_id)
    if sub:
        sub.error = None
    audit(db, user_id=user.id, action="job.retry", entity_type="job", entity_id=job.id, exam_id=job.exam_id,
          stage=job.stage)
    db.commit()
    return job_out(new)


@router.post("/exams/{exam_id}/jobs/retry-failed")
def retry_all_failed(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    failed_subs = list(db.scalars(select(Submission).where(Submission.exam_id == exam.id,
                                                           Submission.status == SubmissionStatus.failed.value)))
    n = 0
    for sub in failed_subs:
        last = db.scalar(select(Job).where(Job.submission_id == sub.id, Job.status == JobStatus.failed.value)
                         .order_by(Job.created_at.desc()))
        if last and queue.retry_failed(db, last):
            sub.error = None
            n += 1
    db.commit()
    return {"retried": n}


# ---------------------------------------------------------------- files (always authorised, never public URLs)


def _pdf_response(data: bytes, filename: str, download: bool) -> Response:
    disp = "attachment" if download else "inline"
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'{disp}; filename="{filename}"',
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/submissions/{sid}/original.pdf")
def original_pdf(sid: str, download: bool = False, user: User = Depends(require_teacher),
                 db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    try:
        data = read_bytes(sub.file)
    except FileNotFoundError:
        raise HTTPException(410, "The file was deleted under the retention policy.")
    return _pdf_response(data, f"{sub.anon_code}.pdf", download)


@router.get("/submissions/{sid}/annotated.pdf")
def annotated_pdf(sid: str, basis: str = "ai", download: bool = False, user: User = Depends(require_teacher),
                  db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    ad = db.scalar(select(AnnotatedDocument).where(AnnotatedDocument.submission_id == sub.id,
                                                   AnnotatedDocument.basis == basis,
                                                   AnnotatedDocument.is_current.is_(True)))
    if not ad:
        raise HTTPException(404, "No annotated copy yet.")
    try:
        data = read_bytes(db.get(StoredFile, ad.file_id))
    except FileNotFoundError:
        raise HTTPException(410, "The file was deleted under the retention policy.")
    return _pdf_response(data, f"{sub.anon_code}_annotated.pdf", download)


@router.get("/submissions/{sid}/pages/{index}.png")
def page_png(sid: str, index: int, dpi: int = Query(110, ge=50, le=200), user: User = Depends(require_teacher),
             db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    page = db.scalar(select(Page).where(Page.submission_id == sub.id, Page.index == index))
    if page is None:
        raise HTTPException(404, "Page not found.")
    try:
        data = read_bytes(sub.file)
    except FileNotFoundError:
        raise HTTPException(410, "The file was deleted under the retention policy.")
    png = render_page_png_cached(data, sub.file.storage_key, index, page.rotation_correction, dpi)
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.patch("/submissions/{sid}/pages/{index}")
def patch_page(sid: str, index: int, body: dict, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    """Exclude a page (e.g. cover sheet with identity details, rough work) from evaluation."""
    sub = _sub(db, sid, user)
    page = db.scalar(select(Page).where(Page.submission_id == sub.id, Page.index == index))
    if page is None:
        raise HTTPException(404, "Page not found.")
    page.excluded = bool(body.get("excluded"))
    db.commit()
    return {"index": page.index, "excluded": page.excluded}


# ---------------------------------------------------------------- segments & question mapping


@router.get("/submissions/{sid}/layout")
def layout(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = _sub(db, sid, user)
    segs = db.scalars(select(Segment).where(Segment.submission_id == sub.id)
                      .order_by(Segment.page_index, Segment.order_index))
    assigns = db.scalars(select(QuestionAssignment).where(QuestionAssignment.submission_id == sub.id))
    annots: list[dict[str, Any]] = []
    for basis in ("ai", "final"):
        ad = db.scalar(select(AnnotatedDocument).where(AnnotatedDocument.submission_id == sub.id,
                                                       AnnotatedDocument.basis == basis,
                                                       AnnotatedDocument.is_current.is_(True)))
        if ad:
            for a in db.scalars(select(Annotation).where(Annotation.annotated_document_id == ad.id)):
                annots.append({"basis": basis, "criterion_evaluation_id": a.criterion_evaluation_id,
                               "evidence_id": a.evidence_id, "marker": a.marker, "status": a.status,
                               "color": a.color, "page_index": a.page_index, "x": a.x, "y": a.y, "w": a.w, "h": a.h})
    return {
        "segments": [{"key": s.key, "page_index": s.page_index, "kind": s.kind, "text": s.text, "x": s.x, "y": s.y,
                      "w": s.w, "h": s.h, "source": s.source, "legible": s.legible} for s in segs],
        "assignments": [{"question_id": a.question_id, "segment_keys": a.segment_keys, "method": a.method,
                         "confidence": a.confidence, "needs_review": a.needs_review, "notes": a.notes}
                        for a in assigns],
        "annotations": annots,
    }


class AssignmentIn(BaseModel):
    assignments: dict[str, list[str]]  # question_id -> segment keys


@router.put("/submissions/{sid}/assignments")
def set_assignments(sid: str, body: AssignmentIn, user: User = Depends(require_teacher),
                    db: Session = Depends(get_db)):
    """Teacher corrects which content answers which question, then the affected questions are re-evaluated."""
    sub = _sub(db, sid, user)
    if sub.status in (SubmissionStatus.approved.value, SubmissionStatus.published.value):
        raise HTTPException(409, "Reopen the script before changing the question mapping.")
    exam = sub.exam
    leaves = {q.id for q in rubric_svc.leaf_questions(exam)}
    keys = set(db.scalars(select(Segment.key).where(Segment.submission_id == sub.id)))
    seen: set[str] = set()
    for qid, ks in body.assignments.items():
        if qid not in leaves:
            raise HTTPException(422, "Unknown question.")
        for k in ks:
            if k not in keys:
                raise HTTPException(422, f"Unknown segment {k}.")
            if k in seen:
                raise HTTPException(422, f"Segment {k} is assigned to more than one question.")
            seen.add(k)
    existing = {a.question_id: a for a in db.scalars(select(QuestionAssignment).where(
        QuestionAssignment.submission_id == sub.id))}
    changed: list[str] = []
    for qid in leaves:
        new_keys = body.assignments.get(qid, [])
        a = existing.get(qid)
        if a is None:
            a = QuestionAssignment(submission_id=sub.id, question_id=qid, segment_keys=[], method="teacher")
            db.add(a)
        if list(a.segment_keys) != new_keys:
            changed.append(qid)
        a.segment_keys, a.method, a.confidence, a.needs_review, a.notes = new_keys, "teacher", "high", False, ""
    waiting = sub.status == SubmissionStatus.needs_attention.value
    sub.flags = [f for f in (sub.flags or []) if f.get("code") not in
                 ("unassigned_content", "no_question_labels", "identification_fallback", "identification_repaired")]
    audit(db, user_id=user.id, action="submission.question_mapping", entity_type="submission", entity_id=sub.id,
          exam_id=sub.exam_id, changed_questions=len(changed))
    db.flush()
    if waiting:
        # The script stopped before marking because its mapping was uncertain: the teacher's mapping is now
        # the mapping, and every question is marked with it.
        queue.cancel_for_submission(db, sub.id)
        sub.status = SubmissionStatus.queued.value
        queue.enqueue(db, sub, JobStage.evaluate.value, {"force": True})
    elif changed:
        queue.cancel_for_submission(db, sub.id)
        sub.status = SubmissionStatus.queued.value
        queue.enqueue(db, sub, JobStage.evaluate.value, {"force": True, "question_ids": changed})
    db.commit()
    return {"changed": len(changed)}
