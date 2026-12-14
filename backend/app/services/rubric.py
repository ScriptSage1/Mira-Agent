"""Rubric management: validation, versioning (hash) and templates."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.harness import CriterionSpec, PenaltySpec, is_step_multiple
from ..models import Exam, Question, QuestionEvaluation, RubricCriterion, RubricPenalty
from . import choice

QUESTION_TYPES = ["descriptive", "mathematical", "programming", "diagram", "multi_step", "short"]


def leaf_questions(exam: Exam) -> list[Question]:
    parent_ids = {q.parent_id for q in exam.questions if q.parent_id}
    return [q for q in exam.questions if q.id not in parent_ids]


def validate_question(question: Question, exam: Exam) -> dict[str, list[str]]:
    """Errors block evaluation; warnings are shown to the teacher."""
    errors: list[str] = []
    warnings: list[str] = []
    step = exam.mark_step
    if question.max_marks <= 0:
        errors.append("Maximum marks must be greater than 0.")
    elif not is_step_multiple(question.max_marks, step):
        errors.append(f"Maximum marks must be a multiple of the mark step ({step:g}).")
    is_parent = any(q.parent_id == question.id for q in exam.questions)
    if is_parent:
        child_total = sum(q.max_marks for q in exam.questions if q.parent_id == question.id)
        if child_total > question.max_marks + 1e-9:
            errors.append(f"Sub-questions total {child_total:g} marks, more than this question's {question.max_marks:g}.")
        return {"errors": errors, "warnings": warnings}
    if not question.criteria:
        errors.append("Add at least one evaluation criterion.")
    total = sum(c.max_marks for c in question.criteria)
    if total > question.max_marks + 1e-9:
        errors.append(f"Criteria total {total:g} marks, more than the question's maximum of {question.max_marks:g}.")
    elif question.criteria and total < question.max_marks - 1e-9:
        warnings.append(f"Criteria total {total:g} of {question.max_marks:g} marks; students cannot reach full marks.")
    keys = set()
    for c in question.criteria:
        label = f"{c.key} ({c.title or 'untitled'})"
        if not c.title.strip():
            errors.append(f"{c.key}: add a title.")
        if c.max_marks <= 0:
            errors.append(f"{label}: maximum marks must be greater than 0.")
        elif not is_step_multiple(c.max_marks, step):
            errors.append(f"{label}: maximum marks must be a multiple of {step:g}.")
        if c.key in keys:
            errors.append(f"Duplicate criterion key {c.key}.")
        keys.add(c.key)
        for r in c.partial_rules or []:
            m = float(r.get("marks", 0))
            if not str(r.get("condition", "")).strip():
                errors.append(f"{label}: a partial-credit rule has no condition.")
            if not (0 < m < c.max_marks):
                errors.append(f"{label}: partial-credit marks ({m:g}) must be between 0 and {c.max_marks:g}.")
            elif not is_step_multiple(m, step):
                errors.append(f"{label}: partial-credit marks ({m:g}) must be a multiple of {step:g}.")
        if not (c.description.strip() or c.full_credit.strip()):
            warnings.append(f"{label}: describe the expected answer so the evaluation is consistent.")
    for p in question.penalties:
        if p.marks <= 0 or not is_step_multiple(p.marks, step):
            errors.append(f"Penalty {p.key}: deduction must be a positive multiple of {step:g}.")
        if not p.description.strip():
            errors.append(f"Penalty {p.key}: add a description.")
    return {"errors": errors, "warnings": warnings}


def validate_exam(exam: Exam) -> dict[str, Any]:
    per_q = {q.id: validate_question(q, exam) for q in exam.questions}
    top = [q for q in exam.questions if q.parent_id is None]
    ruled = choice.has_rules(exam)
    total = choice.max_achievable(exam) if ruled else sum(q.max_marks for q in top)
    exam_errors: list[str] = []
    exam_warnings: list[str] = []
    if not exam.questions:
        exam_errors.append("Add questions before evaluating.")
    if ruled and exam.answer_count and exam.answer_count > choice.choices(exam):
        exam_warnings.append(f"The paper asks for {exam.answer_count} answers, but its alternatives leave only "
                             f"{choice.choices(exam)} choices. Untick the rule that does not apply.")
    for g in choice.groups(exam):
        marks = {q.max_marks for q in top if q.number in g}
        if len(marks) > 1:
            exam_warnings.append(f"Alternatives {' or '.join(g)} carry different marks.")
    if exam.max_marks and abs(total - exam.max_marks) > 1e-9:
        if ruled:
            exam_errors.append(f"Under the answering rules ({choice.describe(exam)}) a student can score at most "
                               f"{total:g} marks; the examination maximum is {exam.max_marks:g}.")
        else:
            (exam_errors if total > exam.max_marks else exam_warnings).append(
                f"Questions total {total:g} marks; the examination maximum is {exam.max_marks:g}.")
    ready = not exam_errors and all(not v["errors"] for v in per_q.values())
    return {"ready": ready, "exam_errors": exam_errors, "exam_warnings": exam_warnings, "questions": per_q,
            "questions_total": total, "paper_total": sum(q.max_marks for q in top),
            "rules": choice.describe(exam) if ruled else ""}


def rubric_hash(question: Question, exam: Exam) -> str:
    """Everything an evaluation depends on. A change marks existing evaluations as stale."""
    payload = {
        "exam": [exam.instructions, exam.mark_step],
        "q": [question.number, question.text, question.max_marks, question.question_type, question.instructions],
        "c": [[c.key, c.title, c.description, c.max_marks, c.full_credit, c.partial_rules, c.alternatives,
               c.common_mistakes, c.instructions] for c in question.criteria],
        "p": [[p.key, p.description, p.marks] for p in question.penalties],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def refresh_hashes(db: Session, exam: Exam) -> None:
    for q in exam.questions:
        q.rubric_hash = rubric_hash(q, exam)
    db.flush()


def stale_evaluations(db: Session, exam: Exam) -> list[QuestionEvaluation]:
    qhash = {q.id: q.rubric_hash for q in exam.questions}
    rows = db.scalars(select(QuestionEvaluation).join(Question).where(
        Question.exam_id == exam.id, QuestionEvaluation.is_current.is_(True)))
    return [qe for qe in rows if qhash.get(qe.question_id) and qe.rubric_hash != qhash[qe.question_id]]


def replace_rubric(db: Session, question: Question, criteria: list[dict[str, Any]],
                   penalties: list[dict[str, Any]]) -> None:
    """Replace criteria/penalties from editor payload. Keys follow display order (C1, C2… / D1…)."""
    # Give existing rows temporary keys first so reordering cannot violate the unique (question, key) index.
    for i, c in enumerate(question.criteria):
        c.key = f"~{i}"
    for i, p in enumerate(question.penalties):
        p.key = f"~{i}"
    db.flush()
    existing = {c.id: c for c in question.criteria}
    new_list: list[RubricCriterion] = []
    for i, data in enumerate(criteria):
        c = existing.get(data.get("id") or "") or RubricCriterion()
        c.key = f"C{i + 1}"
        c.order_index = i
        c.title = str(data.get("title", "")).strip()[:255]
        c.description = str(data.get("description", ""))
        c.max_marks = float(data.get("max_marks", 0) or 0)
        c.full_credit = str(data.get("full_credit", ""))
        c.partial_rules = [{"condition": str(r.get("condition", "")).strip(), "marks": float(r.get("marks", 0) or 0)}
                           for r in data.get("partial_rules", []) or []]
        c.alternatives = str(data.get("alternatives", ""))
        c.common_mistakes = str(data.get("common_mistakes", ""))
        c.instructions = str(data.get("instructions", ""))
        new_list.append(c)
    question.criteria = new_list
    pen_existing = {p.id: p for p in question.penalties}
    pens: list[RubricPenalty] = []
    for i, data in enumerate(penalties):
        p = pen_existing.get(data.get("id") or "") or RubricPenalty()
        p.key = f"D{i + 1}"
        p.order_index = i
        p.description = str(data.get("description", "")).strip()
        p.marks = float(data.get("marks", 0) or 0)
        pens.append(p)
    question.penalties = pens


def criterion_specs(question: Question) -> list[CriterionSpec]:
    return [CriterionSpec(key=c.key, title=c.title, max_marks=c.max_marks, description=c.description,
                          full_credit=c.full_credit, partial_rules=list(c.partial_rules or []),
                          alternatives=c.alternatives, common_mistakes=c.common_mistakes,
                          instructions=c.instructions, id=c.id) for c in question.criteria]


def penalty_specs(question: Question) -> list[PenaltySpec]:
    return [PenaltySpec(key=p.key, description=p.description, marks=p.marks, id=p.id) for p in question.penalties]


def rubric_as_template(question: Question) -> tuple[list[dict], list[dict]]:
    crit = [{"title": c.title, "description": c.description, "max_marks": c.max_marks, "full_credit": c.full_credit,
             "partial_rules": c.partial_rules, "alternatives": c.alternatives, "common_mistakes": c.common_mistakes,
             "instructions": c.instructions} for c in question.criteria]
    pens = [{"description": p.description, "marks": p.marks} for p in question.penalties]
    return crit, pens
