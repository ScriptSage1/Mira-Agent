"""Result publication: frozen, student-facing snapshots.

A snapshot contains only what students may see: final marks, criterion statuses, teacher-approved
feedback and annotation boxes built from verified evidence. It never contains AI reasoning that was
not approved, internal teacher comments, review flags or other students' data.
"""
from __future__ import annotations

from ..feedback import public_feedback

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..models import (
    AnnotatedDocument,
    Annotation,
    Exam,
    Page,
    PublishedResult,
    Question,
    QuestionEvaluation,
    Submission,
    SubmissionStatus,
    User,
)
from ..pipeline.annotate import annotate_submission
from . import choice, scoring
from . import rubric as rubric_svc


def question_totals(exam: Exam, questions: list[dict]) -> list[dict]:
    """Use the saved grouping and counted decisions, including for best-of-N papers."""
    by_id = {q.id: q for q in exam.questions}
    # Older publications saved only the part number.
    parents = {q.number: choice.main_of(q, by_id).number for q in exam.questions}
    totals = {}
    for part in questions:
        number = part.get("main_number") or parents.get(part["number"], part["number"])
        row = totals.setdefault(number, {"number": number, "score": 0, "max_marks": 0,
                                         "counted": part.get("counted", True)})
        for field in ("score", "max_marks"):
            row[field] = round(row[field] + part[field], 4)
    return list(totals.values())


def build_snapshot(db: Session, exam: Exam, sub: Submission, ad: AnnotatedDocument) -> dict[str, Any]:
    qes = list(db.scalars(select(QuestionEvaluation).join(Question, Question.id == QuestionEvaluation.question_id)
                          .where(QuestionEvaluation.submission_id == sub.id, QuestionEvaluation.is_current.is_(True))
                          .order_by(Question.order_index)))
    annotations = list(db.scalars(select(Annotation).where(Annotation.annotated_document_id == ad.id)))
    pages = list(db.scalars(select(Page).where(Page.submission_id == sub.id).order_by(Page.index)))
    by_id = {q.id: q for q in exam.questions}
    ruled = choice.has_rules(exam)
    keep = choice.counted(exam, scoring.main_scores(exam, qes, "final_score")) if ruled else None
    questions = []
    for qe in qes:
        questions.append({
            "number": qe.question.number,
            "main_number": choice.main_of(qe.question, by_id).number,
            "counted": keep is None or choice.main_of(qe.question, by_id).id in keep,
            "text": qe.question.text,
            "max_marks": qe.max_marks,
            "score": qe.final_score,
            "feedback": public_feedback(qe.final_feedback),
            "criteria": [{
                "key": c.criterion_key, "title": c.criterion_title, "max_marks": c.max_marks,
                "marks": c.final_marks, "status": c.final_status, "feedback": public_feedback(c.final_reason),
                "criterion_evaluation_id": c.id,
            } for c in qe.criteria],
            "penalties": [{"description": p.description, "marks": p.final_marks}
                          for p in qe.penalties if p.final_applied],
        })
    return {
        "exam": {"name": exam.name, "subject": exam.subject, "course": exam.course, "semester": exam.semester,
                 "date": exam.exam_date.isoformat() if exam.exam_date else None},
        "total": scoring.counted_total(exam, qes, "final_score"),
        "max_total": choice.max_achievable(exam) if ruled else sum(q["max_marks"] for q in questions),
        "rules": choice.describe(exam) if ruled else "",
        "questions": questions,
        "pages": [{"index": p.index, "width": p.width, "height": p.height} for p in pages],
        "annotations": [{
            "page_index": a.page_index, "x": a.x, "y": a.y, "w": a.w, "h": a.h, "color": a.color,
            "status": a.status, "marker": a.marker, "criterion_evaluation_id": a.criterion_evaluation_id,
        } for a in annotations],
        "legend": [{"color": "#1a8c45", "label": "Criterion fully satisfied"},
                   {"color": "#d98505", "label": "Criterion partially satisfied"}],
    }


def publish(db: Session, exam: Exam, user: User, submission_ids: list[str] | None = None) -> dict[str, Any]:
    rubric_svc.refresh_hashes(db, exam)
    stale = rubric_svc.stale_evaluations(db, exam)
    q = select(Submission).where(Submission.exam_id == exam.id, Submission.status == SubmissionStatus.approved.value)
    if submission_ids:
        q = q.where(Submission.id.in_(submission_ids))
    subs = list(db.scalars(q))
    stale_subs = {qe.submission_id for qe in stale}
    published, skipped = [], []
    for sub in subs:
        if sub.id in stale_subs:
            skipped.append({"submission_id": sub.id, "reason": "rubric changed after evaluation"})
            continue
        if not sub.student_id:
            skipped.append({"submission_id": sub.id, "reason": "no student linked to this script"})
            continue
        ad = db.scalar(select(AnnotatedDocument).where(AnnotatedDocument.submission_id == sub.id,
                                                       AnnotatedDocument.basis == "final",
                                                       AnnotatedDocument.is_current.is_(True)))
        if ad is None or (sub.approved_at and ad.created_at and _aware(ad.created_at) < _aware(sub.approved_at)):
            ad = annotate_submission(db, sub, "final", user.id)
        snap = build_snapshot(db, exam, sub, ad)
        pr = db.scalar(select(PublishedResult).where(PublishedResult.submission_id == sub.id))
        if pr is None:
            pr = PublishedResult(submission_id=sub.id, exam_id=exam.id, student_id=sub.student_id,
                                 total=snap["total"], max_total=snap["max_total"], snapshot=snap,
                                 annotated_file_id=ad.file_id, published_by=user.id)
            db.add(pr)
        else:
            pr.student_id = sub.student_id
            pr.total, pr.max_total, pr.snapshot = snap["total"], snap["max_total"], snap
            pr.annotated_file_id = ad.file_id
            pr.published_by = user.id
            pr.published_at = datetime.now(timezone.utc)
            pr.withdrawn = False
        sub.status = SubmissionStatus.published.value
        published.append(sub.id)
    if published:
        exam.published_at = datetime.now(timezone.utc)
    audit(db, user_id=user.id, action="exam.publish", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          published=len(published), skipped=len(skipped))
    return {"published": len(published), "skipped": skipped}


def unpublish(db: Session, exam: Exam, user: User) -> int:
    n = 0
    for pr in db.scalars(select(PublishedResult).where(PublishedResult.exam_id == exam.id,
                                                       PublishedResult.withdrawn.is_(False))):
        pr.withdrawn = True
        sub = db.get(Submission, pr.submission_id)
        if sub and sub.status == SubmissionStatus.published.value:
            sub.status = SubmissionStatus.approved.value
        n += 1
    audit(db, user_id=user.id, action="exam.unpublish", entity_type="exam", entity_id=exam.id, exam_id=exam.id,
          withdrawn=n)
    return n


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
