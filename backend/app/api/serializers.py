from __future__ import annotations

from ..feedback import public_feedback

from typing import Any

from ..models import (
    CriterionEvaluation,
    Exam,
    Job,
    Question,
    QuestionEvaluation,
    Student,
    Submission,
    User,
)


def user_out(u: User) -> dict[str, Any]:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role}


def student_out(s: Student | None) -> dict[str, Any] | None:
    if s is None:
        return None
    return {"id": s.id, "roll_number": s.roll_number, "name": s.name, "email": s.email, "program": s.program,
            "has_account": s.user_id is not None}


def exam_out(e: Exam) -> dict[str, Any]:
    return {
        "id": e.id, "name": e.name, "subject": e.subject, "course": e.course, "semester": e.semester,
        "exam_date": e.exam_date.isoformat() if e.exam_date else None, "max_marks": e.max_marks,
        "instructions": e.instructions, "mark_step": e.mark_step,
        "has_question_paper": e.question_paper_file_id is not None, "processing_paused": e.processing_paused,
        "has_marking_scheme": e.marking_scheme_file_id is not None, "answer_count": e.answer_count,
        "retention_days": e.retention_days, "published_at": e.published_at.isoformat() if e.published_at else None,
        "created_at": e.created_at.isoformat(), "updated_at": e.updated_at.isoformat() if e.updated_at else None,
    }


def question_out(q: Question) -> dict[str, Any]:
    return {
        "id": q.id, "parent_id": q.parent_id, "number": q.number, "order_index": q.order_index, "text": q.text,
        "max_marks": q.max_marks, "question_type": q.question_type, "instructions": q.instructions,
        "choice_group": q.choice_group,
        "criteria": [{
            "id": c.id, "key": c.key, "title": c.title, "description": c.description, "max_marks": c.max_marks,
            "full_credit": c.full_credit, "partial_rules": c.partial_rules or [], "alternatives": c.alternatives,
            "common_mistakes": c.common_mistakes, "instructions": c.instructions,
        } for c in q.criteria],
        "penalties": [{"id": p.id, "key": p.key, "description": p.description, "marks": p.marks} for p in q.penalties],
    }


def submission_out(s: Submission) -> dict[str, Any]:
    return {
        "id": s.id, "exam_id": s.exam_id, "anon_code": s.anon_code, "original_filename": s.original_filename,
        "page_count": s.page_count, "status": s.status, "flags": s.flags or [], "is_calibration": s.is_calibration,
        "attention_acknowledged": s.attention_acknowledged, "error": s.error, "total_ai": s.total_ai,
        "total_final": s.total_final, "student": student_out(s.student), "document_report": s.document_report or {},
        "approved_at": s.approved_at.isoformat() if s.approved_at else None,
        "created_at": s.created_at.isoformat(), "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


def job_out(j: Job) -> dict[str, Any]:
    return {"id": j.id, "submission_id": j.submission_id, "stage": j.stage, "status": j.status,
            "attempts": j.attempts, "max_attempts": j.max_attempts, "last_error": j.last_error,
            "run_after": j.run_after.isoformat() if j.run_after else None,
            "created_at": j.created_at.isoformat(), "finished_at": j.finished_at.isoformat() if j.finished_at else None}


def criterion_eval_out(c: CriterionEvaluation) -> dict[str, Any]:
    return {
        "id": c.id, "criterion_id": c.criterion_id, "key": c.criterion_key, "title": c.criterion_title,
        "max_marks": c.max_marks,
        "ai": {"status": c.ai_status, "marks": c.ai_marks, "reason": c.ai_reason, "partial_rule": c.ai_partial_rule,
               "requires_review": c.ai_requires_review, "review_reason": c.ai_review_reason},
        "final": {"status": c.final_status, "marks": c.final_marks, "reason": public_feedback(c.final_reason)},
        "teacher_comment": c.teacher_comment, "overridden": c.overridden,
        "overridden_at": c.overridden_at.isoformat() if c.overridden_at else None,
        "evidence": [{"id": e.id, "page_index": e.page_index, "x": e.x, "y": e.y, "w": e.w, "h": e.h,
                      "segment_keys": e.segment_keys, "excerpt": e.excerpt, "verified": e.verified}
                     for e in c.evidence],
    }


def question_eval_out(qe: QuestionEvaluation, current_hash: str | None) -> dict[str, Any]:
    return {
        "id": qe.id, "question_id": qe.question_id, "question_number": qe.question.number,
        "question_text": qe.question.text, "max_marks": qe.max_marks, "answer_state": qe.answer_state,
        "provider": qe.provider, "model": qe.model, "is_mock": qe.is_mock, "ai_score": qe.ai_score,
        "final_score": qe.final_score, "ai_feedback": qe.ai_feedback, "final_feedback": public_feedback(qe.final_feedback),
        "teacher_note": qe.teacher_note, "requires_review": qe.requires_review, "review_reasons": qe.review_reasons,
        "teacher_edited": qe.teacher_edited, "reviewed": qe.reviewed,
        "stale": current_hash is not None and qe.rubric_hash != current_hash,
        "failed": bool((qe.ai_output or {}).get("failure")),
        "criteria": [criterion_eval_out(c) for c in qe.criteria],
        "penalties": [{"id": p.id, "key": p.penalty_key, "description": p.description, "max_marks": p.max_marks,
                       "ai_applied": p.ai_applied, "ai_marks": p.ai_marks, "ai_reason": p.ai_reason,
                       "final_applied": p.final_applied, "final_marks": p.final_marks} for p in qe.penalties],
        "created_at": qe.created_at.isoformat(),
    }
