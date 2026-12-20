"""Stage C orchestration: evaluate every (or selected) question of a script and store the results.

The model only ever sees the anonymous script code, the rubric and the located answer content.
AI output is stored in ``ai_*`` fields; ``final_*`` fields start as copies for the teacher to edit.
"""
from __future__ import annotations

import logging
from typing import Iterable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..ai import harness
from ..ai.parallel import map_in_order
from ..ai.providers.base import ModelProvider
from ..models import (
    CriterionEvaluation,
    EvaluationRun,
    EvidenceLocation,
    Exam,
    Page,
    PenaltyEvaluation,
    Question,
    QuestionAssignment,
    QuestionEvaluation,
    Segment,
    Submission,
)
from ..pipeline.coords import NormBox, open_working_copy, union
from ..pipeline.identify import normalize_qnum, written_letters
from ..pipeline.render import crop_region_png
from ..storage import read_bytes
from . import choice
from . import rubric as rubric_svc
from .scoring import recompute_totals

log = logging.getLogger(__name__)

MAX_IMAGES_PER_QUESTION = 4


def question_context(exam: Exam, q: Question, anon_code: str) -> harness.QuestionContext:
    text = q.text
    if q.parent_id:
        parent = next((p for p in exam.questions if p.id == q.parent_id), None)
        if parent and parent.text:
            text = f"(Part of question {parent.number}: {parent.text})\n{q.text}"
    return harness.QuestionContext(
        exam_name=exam.name, subject=exam.subject, general_instructions=exam.instructions,
        mark_step=exam.mark_step, question_number=q.number, question_type=q.question_type,
        question_text=text, question_instructions=q.instructions, question_max=q.max_marks,
        criteria=rubric_svc.criterion_specs(q), penalties=rubric_svc.penalty_specs(q), anon_code=anon_code)


def _images_for(doc, answer: list[harness.SegmentInfo]) -> list[harness.ImageInput]:
    """Figures always; for handwritten (OCR) answers also the answer region per page so the model
    can check transcriptions and read diagrams/equations directly."""
    images: list[harness.ImageInput] = []
    for s in answer:
        if s.kind in ("figure", "table") and len(images) < MAX_IMAGES_PER_QUESTION:
            images.append(harness.ImageInput(f"{s.kind} segment {s.key} (page {s.page_index + 1})",
                                             crop_region_png(doc[s.page_index], s.box)))
    if any(s.source.startswith("ocr") for s in answer):
        by_page: dict[int, list[harness.SegmentInfo]] = {}
        for s in answer:
            by_page.setdefault(s.page_index, []).append(s)
        for page_index, segs in sorted(by_page.items()):
            if len(images) >= MAX_IMAGES_PER_QUESTION:
                break
            box = union(x.box for x in segs)
            keys = f"{segs[0].key} … {segs[-1].key}" if len(segs) > 1 else segs[0].key
            images.append(harness.ImageInput(f"answer region on page {page_index + 1} (segments {keys})",
                                             crop_region_png(doc[page_index], box, dpi=170, max_side=1800)))
    return images


def evaluate_submission(db: Session, sub: Submission, provider: ModelProvider, run: EvaluationRun | None,
                        question_ids: Iterable[str] | None = None, commit_each: bool = True) -> None:
    """Model calls are made with no pending writes, and each question is committed on its own, so a
    long batch never holds a database write lock while waiting for the model."""
    exam = db.get(Exam, sub.exam_id)
    assert exam is not None
    rubric_svc.refresh_hashes(db, exam)
    if commit_each:
        db.commit()
    leaves = rubric_svc.leaf_questions(exam)
    if question_ids is not None:
        wanted = set(question_ids)
        leaves = [q for q in leaves if q.id in wanted]
    segs = list(db.scalars(select(Segment).where(Segment.submission_id == sub.id)
                           .order_by(Segment.page_index, Segment.order_index)))
    all_infos = {s.key: harness.SegmentInfo(s.key, s.page_index, s.kind, s.text, NormBox(s.x, s.y, s.w, s.h),
                                            s.source, s.legible)
                 for s in segs if s.kind != "header"}
    assignments = {a.question_id: a for a in db.scalars(
        select(QuestionAssignment).where(QuestionAssignment.submission_id == sub.id))}
    used = {k for a in assignments.values() for k in a.segment_keys}
    unassigned_text = written_letters([s for s in segs if s.kind not in ("header", "crossed_out") and s.key not in used])
    by_id = {q.id: q for q in exam.questions}
    answered_mains = {choice.main_of(by_id[qid], by_id).id for qid, a in assignments.items()
                      if a.segment_keys and qid in by_id}
    pages = {p.index: p for p in db.scalars(select(Page).where(Page.submission_id == sub.id))}
    doc = open_working_copy(read_bytes(sub.file), {i: p.rotation_correction for i, p in pages.items()})

    def evaluate(item) -> harness.ValidatedEvaluation:  # runs on another thread: plain data only, no database
        ctx, answer, images, extra, note = item
        if not answer:
            return harness.missing_answer_evaluation(ctx, provider, note)
        return harness.evaluate_question(provider, ctx, answer, all_infos, images, extra)

    work = []
    try:
        for q in leaves:
            ctx = question_context(exam, q, sub.anon_code)
            a = assignments.get(q.id)
            keys = a.segment_keys if a else []
            answer = [all_infos[k] for k in keys if k in all_infos]
            extra: list[str] = []
            if a and a.needs_review:
                extra.append("Check that the right writing was matched to this question (Answer mapping tab)."
                             + (f" {a.notes}" if a.notes and a.confidence == "low" else ""))
            if any(not s.legible for s in answer):
                extra.append("Parts of this answer could not be read reliably.")
            if any(pages.get(s.page_index) and pages[s.page_index].excluded for s in answer):
                answer = [s for s in answer if not pages[s.page_index].excluded]
            note = None
            if not answer:
                note = ("No answer was found, but some of the student's writing is not matched to any question. "
                        "Check the Answer mapping tab."
                        if unassigned_text >= 40 and not _skipped_by_choice(exam, q, by_id, answered_mains) else None)
            work.append((ctx, answer, _images_for(doc, answer), extra, note))
    finally:
        doc.close()
    for result, q in zip(map_in_order(provider, evaluate, work), leaves):
        store_result(db, sub, q, result, run)
        recompute_totals(db, sub)
        if commit_each:
            db.commit()
    recompute_totals(db, sub)


def _skipped_by_choice(exam: Exam, q: Question, by_id: dict[str, Question], answered_mains: set[str]) -> bool:
    """True when the paper let the student leave this question out and they answered enough others."""
    if not choice.has_rules(exam):
        return False
    main = choice.main_of(q, by_id)
    if main.choice_group and any(by_id[m].choice_group == main.choice_group for m in answered_mains if m != main.id):
        return True
    return bool(exam.answer_count) and len(answered_mains) >= exam.answer_count


def store_result(db: Session, sub: Submission, q: Question, result: harness.ValidatedEvaluation,
                 run: EvaluationRun | None) -> QuestionEvaluation:
    # Retire the previous current evaluation first (the partial unique index allows only one).
    db.execute(update(QuestionEvaluation).where(
        QuestionEvaluation.submission_id == sub.id, QuestionEvaluation.question_id == q.id,
        QuestionEvaluation.is_current.is_(True)).values(is_current=False))
    db.flush()
    qe = QuestionEvaluation(
        submission_id=sub.id, question_id=q.id, run_id=run.id if run else None, is_current=True,
        rubric_hash=q.rubric_hash, provider=result.provider, model=result.model, is_mock=result.is_mock,
        max_marks=q.max_marks, answer_state=result.answer_state, ai_score=result.score,
        ai_feedback=result.overall_feedback, ai_output=result.raw, requires_review=result.requires_review,
        review_reasons=result.review_reasons, final_score=result.score, final_feedback=result.overall_feedback)
    db.add(qe)
    db.flush()
    for i, c in enumerate(result.criteria):
        ce = CriterionEvaluation(
            question_evaluation_id=qe.id, criterion_id=c.spec.id, criterion_key=c.spec.key,
            criterion_title=c.spec.title, order_index=i, max_marks=c.spec.max_marks, ai_status=c.status,
            ai_marks=c.marks, ai_reason=c.reason, ai_partial_rule=c.partial_rule,
            ai_requires_review=c.requires_review, ai_review_reason=c.review_reason, final_status=c.status,
            final_marks=c.marks, final_reason=c.reason)
        db.add(ce)
        db.flush()
        for ev in c.evidence:
            db.add(EvidenceLocation(criterion_evaluation_id=ce.id, page_index=ev.page_index, x=ev.box.x, y=ev.box.y,
                                    w=ev.box.w, h=ev.box.h, segment_keys=ev.segment_keys, excerpt=ev.excerpt,
                                    verified=ev.verified))
    for p in result.penalties:
        db.add(PenaltyEvaluation(question_evaluation_id=qe.id, penalty_key=p.spec.key, description=p.spec.description,
                                 max_marks=p.spec.marks, ai_applied=p.applied, ai_marks=p.marks, ai_reason=p.reason,
                                 final_applied=p.applied, final_marks=p.marks))
    db.flush()
    return qe


def manual_grading_placeholders(db: Session, sub: Submission, user_id: str) -> None:
    """Teacher chose to grade a script by hand (e.g. unreadable scan): empty proposals, clearly marked."""
    exam = db.get(Exam, sub.exam_id)
    assert exam is not None
    rubric_svc.refresh_hashes(db, exam)
    for q in rubric_svc.leaf_questions(exam):
        ctx = question_context(exam, q, sub.anon_code)
        crits = [harness.ValidatedCriterion(spec=c, status="cannot_determine", marks=0.0,
                                            reason="Graded manually by the teacher.", partial_rule=None,
                                            requires_review=True, review_reason="Manual grading", evidence=[])
                 for c in ctx.criteria]
        pens = [harness.ValidatedPenalty(spec=p, applied=False, marks=0.0, reason="") for p in ctx.penalties]
        result = harness.ValidatedEvaluation(
            answer_state="ambiguous", criteria=crits, penalties=pens, score=0.0, overall_feedback="",
            requires_review=True, review_reasons=["Manual grading: no AI proposal."],
            raw={"generated_by": "manual", "user": user_id}, provider="manual", model="none", is_mock=False)
        store_result(db, sub, q, result, None)
    recompute_totals(db, sub)


def question_number_map(exam: Exam) -> dict[str, Question]:
    return {normalize_qnum(q.number): q for q in rubric_svc.leaf_questions(exam)}
