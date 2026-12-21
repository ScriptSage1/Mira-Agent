from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    CalibrationMark,
    CriterionEvaluation,
    Override,
    PenaltyEvaluation,
    Question,
    QuestionAssignment,
    QuestionEvaluation,
    RubricCriterion,
    Submission,
    User,
)
from ..security import get_exam_for_teacher, get_submission_for_teacher, require_teacher
from ..services import choice, publication, scoring
from ..services import calibration as calib_svc
from ..services import review as review_svc
from ..services import rubric as rubric_svc
from .serializers import question_eval_out, submission_out

router = APIRouter(prefix="/api", tags=["review"])


@router.get("/submissions/{sid}/marks")
def marks_summary(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = get_submission_for_teacher(db, sid, user)
    exam = sub.exam
    qes = scoring.current_evaluations(db, sid)
    scores = scoring.main_scores(exam, qes, "final_score")
    counted = choice.counted(exam, scores)
    return [{"number": q.number, "score": round(scores[q.id], 4), "max_marks": q.max_marks,
             "counted": q.id in counted} for q in choice.main_questions(exam) if q.id in scores]


@router.get("/submissions/{sid}/evaluation")
def get_evaluation(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = get_submission_for_teacher(db, sid, user)
    exam = sub.exam
    rubric_svc.refresh_hashes(db, exam)
    db.commit()
    hashes = {q.id: q.rubric_hash for q in exam.questions}
    qes = list(db.scalars(select(QuestionEvaluation).join(Question, Question.id == QuestionEvaluation.question_id)
                          .where(QuestionEvaluation.submission_id == sub.id, QuestionEvaluation.is_current.is_(True))
                          .order_by(Question.order_index)))
    assigns = {a.question_id: a for a in db.scalars(select(QuestionAssignment).where(
        QuestionAssignment.submission_id == sub.id))}
    questions = []
    for qe in qes:
        d = question_eval_out(qe, hashes.get(qe.question_id))
        a = assigns.get(qe.question_id)
        d["identification"] = ({"method": a.method, "confidence": a.confidence, "needs_review": a.needs_review,
                                "notes": a.notes, "segment_count": len(a.segment_keys)} if a else None)
        questions.append(d)
    # Neighbours for fast keyboard navigation through the batch.
    order = list(db.scalars(select(Submission.id).where(Submission.exam_id == exam.id).order_by(Submission.created_at)))
    i = order.index(sub.id)
    return {
        "submission": submission_out(sub),
        "exam": {"id": exam.id, "name": exam.name, "mark_step": exam.mark_step, "max_marks": exam.max_marks,
                 "rules": choice.describe(exam) or None},
        "questions": questions,
        "leaf_questions": [{"id": q.id, "number": q.number, "max_marks": q.max_marks}
                           for q in rubric_svc.leaf_questions(exam)],
        "prev_id": order[i - 1] if i > 0 else None,
        "next_id": order[i + 1] if i + 1 < len(order) else None,
    }


class CriterionPatch(BaseModel):
    marks: Optional[float] = None
    status: Optional[str] = None
    final_reason: Optional[str] = None
    teacher_comment: Optional[str] = None
    override_reason: Optional[str] = None


def _criterion(db: Session, cid: str, user: User) -> tuple[CriterionEvaluation, Submission]:
    ce = db.get(CriterionEvaluation, cid)
    if not ce:
        raise HTTPException(404, "Criterion evaluation not found.")
    qe = ce.question_evaluation
    sub = get_submission_for_teacher(db, qe.submission_id, user)
    if not qe.is_current:
        raise HTTPException(409, "This evaluation has been superseded.")
    return ce, sub


@router.patch("/criterion-evaluations/{cid}")
def patch_criterion(cid: str, body: CriterionPatch, user: User = Depends(require_teacher),
                    db: Session = Depends(get_db)):
    ce, sub = _criterion(db, cid, user)
    review_svc.update_criterion(db, sub, ce, user, body.model_dump(exclude_unset=True), sub.exam.mark_step)
    db.commit()
    qe = ce.question_evaluation
    return {"question": question_eval_out(qe, None), "total_final": sub.total_final, "total_ai": sub.total_ai}


class PenaltyPatch(BaseModel):
    applied: bool
    marks: Optional[float] = None


@router.patch("/penalty-evaluations/{pid}")
def patch_penalty(pid: str, body: PenaltyPatch, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    pe = db.get(PenaltyEvaluation, pid)
    if not pe:
        raise HTTPException(404, "Not found.")
    qe = db.get(QuestionEvaluation, pe.question_evaluation_id)
    sub = get_submission_for_teacher(db, qe.submission_id, user)
    review_svc.update_penalty(db, sub, pe, qe, user, body.applied, body.marks, sub.exam.mark_step)
    db.commit()
    return {"question": question_eval_out(qe, None), "total_final": sub.total_final}


class QuestionPatch(BaseModel):
    final_feedback: Optional[str] = None
    teacher_note: Optional[str] = None
    reviewed: Optional[bool] = None


@router.patch("/question-evaluations/{qid}")
def patch_question(qid: str, body: QuestionPatch, user: User = Depends(require_teacher),
                   db: Session = Depends(get_db)):
    qe = db.get(QuestionEvaluation, qid)
    if not qe:
        raise HTTPException(404, "Not found.")
    sub = get_submission_for_teacher(db, qe.submission_id, user)
    review_svc.update_question(db, sub, qe, user, body.model_dump(exclude_unset=True))
    db.commit()
    return {"question": question_eval_out(qe, None)}


@router.post("/submissions/{sid}/approve")
def approve(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = get_submission_for_teacher(db, sid, user)
    review_svc.approve(db, sub, user)
    db.commit()
    return submission_out(sub)


@router.post("/exams/{exam_id}/approve")
def approve_many(exam_id: str, body: dict, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    """Bulk approval of scripts the teacher selected (each is validated individually)."""
    exam = get_exam_for_teacher(db, exam_id, user)
    ids = body.get("submission_ids") or []
    done, errors = 0, []
    for sid in ids:
        sub = db.get(Submission, sid)
        if not sub or sub.exam_id != exam.id:
            continue
        try:
            with db.begin_nested():
                review_svc.approve(db, sub, user)
            done += 1
        except HTTPException as e:
            errors.append({"submission_id": sid, "anon_code": sub.anon_code, "error": e.detail})
    db.commit()
    return {"approved": done, "errors": errors}


@router.post("/submissions/{sid}/reopen")
def reopen(sid: str, body: dict | None = None, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = get_submission_for_teacher(db, sid, user)
    review_svc.reopen(db, sub, user, (body or {}).get("reason", ""))
    db.commit()
    return submission_out(sub)


@router.get("/submissions/{sid}/history")
def history(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = get_submission_for_teacher(db, sid, user)
    rows = db.scalars(select(Override).where(Override.submission_id == sub.id).order_by(Override.created_at.desc()))
    return [{"at": o.created_at.isoformat(), "user": o.user.name, "field": o.field, "old": o.old_value,
             "new": o.new_value, "reason": o.reason, "criterion_evaluation_id": o.criterion_evaluation_id,
             "question_evaluation_id": o.question_evaluation_id} for o in rows]


# ---------------------------------------------------------------- calibration


@router.get("/exams/{exam_id}/calibration")
def calibration_report(exam_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exam = get_exam_for_teacher(db, exam_id, user)
    return calib_svc.report(db, exam)


@router.get("/submissions/{sid}/blind-marks")
def get_blind_marks(sid: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = get_submission_for_teacher(db, sid, user)
    marks = {m.criterion_id: m.marks for m in db.scalars(select(CalibrationMark).where(
        CalibrationMark.submission_id == sub.id))}
    return {"submission": submission_out(sub), "questions": calib_svc.criteria_for_blind_marking(sub.exam),
            "marks": marks}


class BlindMarksIn(BaseModel):
    marks: dict[str, float]  # criterion_id -> marks


@router.put("/submissions/{sid}/blind-marks")
def put_blind_marks(sid: str, body: BlindMarksIn, user: User = Depends(require_teacher),
                    db: Session = Depends(get_db)):
    sub = get_submission_for_teacher(db, sid, user)
    if not sub.is_calibration:
        raise HTTPException(409, "Blind marks can only be entered for calibration scripts.")
    from ..ai.harness import is_step_multiple

    for cid, m in body.marks.items():
        crit = db.get(RubricCriterion, cid)
        if not crit or crit.question.exam_id != sub.exam_id:
            raise HTTPException(422, "Unknown criterion.")
        if m < 0 or m > crit.max_marks or not is_step_multiple(m, sub.exam.mark_step):
            raise HTTPException(422, f"{crit.key}: marks must be a multiple of {sub.exam.mark_step:g} "
                                     f"between 0 and {crit.max_marks:g}.")
        row = db.scalar(select(CalibrationMark).where(CalibrationMark.submission_id == sub.id,
                                                      CalibrationMark.criterion_id == cid))
        if row is None:
            db.add(CalibrationMark(submission_id=sub.id, criterion_id=cid, marks=m, user_id=user.id))
        else:
            row.marks, row.user_id = m, user.id
    db.commit()
    return {"saved": len(body.marks)}
