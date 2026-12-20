"""Calibration and quality assurance.

Two comparisons:
* blind: teacher's independent marks on calibration scripts vs. the AI proposal;
* review: AI proposal vs. the teacher's final marks on every reviewed script (override rates).
These are descriptive statistics over the teacher's own data, not probabilities of correctness.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    CalibrationMark,
    CriterionEvaluation,
    Exam,
    Job,
    JobStatus,
    Question,
    QuestionEvaluation,
    Submission,
    SubmissionStatus,
)

REVIEWED = (SubmissionStatus.approved.value, SubmissionStatus.published.value)


def _stats(pairs: list[tuple[float, float]]) -> dict[str, Any]:
    if not pairs:
        return {"n": 0}
    diffs = [a - t for a, t in pairs]
    n = len(pairs)
    return {
        "n": n,
        "mean_ai": round(sum(a for a, _ in pairs) / n, 3),
        "mean_teacher": round(sum(t for _, t in pairs) / n, 3),
        "bias": round(sum(diffs) / n, 3),  # >0: AI more lenient, <0: AI stricter
        "mae": round(sum(abs(d) for d in diffs) / n, 3),
        "exact_agreement": round(sum(1 for d in diffs if abs(d) < 1e-9) / n, 3),
    }


def _describe(bias: float, mae: float) -> str:
    if mae < 0.05:
        return "agrees closely with the teacher"
    if bias > 0.1:
        return "more lenient than the teacher"
    if bias < -0.1:
        return "stricter than the teacher"
    return "disagrees in both directions"


def report(db: Session, exam: Exam) -> dict[str, Any]:
    questions = {q.id: q for q in exam.questions}
    rows = db.execute(
        select(CriterionEvaluation, QuestionEvaluation, Submission)
        .join(QuestionEvaluation, QuestionEvaluation.id == CriterionEvaluation.question_evaluation_id)
        .join(Submission, Submission.id == QuestionEvaluation.submission_id)
        .where(Submission.exam_id == exam.id, QuestionEvaluation.is_current.is_(True))).all()
    any_mock = any(qe.is_mock for _, qe, _ in rows)
    blind = {(m.submission_id, m.criterion_id): m.marks for m in db.scalars(
        select(CalibrationMark).join(Submission).where(Submission.exam_id == exam.id))}

    blind_pairs: dict[str, list[tuple[float, float]]] = defaultdict(list)
    review_pairs: dict[str, list[tuple[float, float]]] = defaultdict(list)
    disagreements = []
    crit_meta: dict[str, dict[str, Any]] = {}
    for ce, qe, sub in rows:
        if ce.criterion_id is None or qe.provider in ("manual", "application"):
            continue
        q = questions.get(qe.question_id)
        crit_meta[ce.criterion_id] = {"question": q.number if q else "?", "key": ce.criterion_key,
                                      "title": ce.criterion_title, "max_marks": ce.max_marks}
        t = blind.get((sub.id, ce.criterion_id))
        if t is not None:
            blind_pairs[ce.criterion_id].append((ce.ai_marks, t))
            if abs(ce.ai_marks - t) > 1e-9:
                disagreements.append({"submission_id": sub.id, "anon_code": sub.anon_code,
                                      "question": crit_meta[ce.criterion_id]["question"], "criterion": ce.criterion_key,
                                      "ai": ce.ai_marks, "teacher": t, "ai_reason": ce.ai_reason})
        if sub.status in REVIEWED or qe.reviewed:
            review_pairs[ce.criterion_id].append((ce.ai_marks, ce.final_marks))

    def table(pairs: dict[str, list[tuple[float, float]]]) -> list[dict[str, Any]]:
        out = []
        for cid, ps in pairs.items():
            st = _stats(ps)
            st.update(crit_meta[cid])
            st["criterion_id"] = cid
            st["summary"] = _describe(st["bias"], st["mae"])
            if pairs is review_pairs:
                st["override_rate"] = round(sum(1 for a, t in ps if abs(a - t) > 1e-9) / len(ps), 3)
            out.append(st)
        out.sort(key=lambda r: (r["question"], r["key"]))
        return out

    all_blind = [p for ps in blind_pairs.values() for p in ps]
    all_review = [p for ps in review_pairs.values() for p in ps]
    calib_subs = list(db.scalars(select(Submission).where(Submission.exam_id == exam.id,
                                                          Submission.is_calibration.is_(True))))
    # Include retries that succeeded and repeat runs. Count only finished work.
    reported = defaultdict(float)
    for qe in {qe.id: qe for _, qe, _ in rows}.values():
        cost = (qe.ai_output or {}).get("_reported_usd")
        if isinstance(cost, (int, float)):
            reported[qe.submission_id] += cost
    seconds = defaultdict(float)
    jobs = db.execute(select(Job.submission_id, Job.started_at, Job.finished_at).where(
        Job.exam_id == exam.id, Job.status == JobStatus.succeeded.value,
        Job.started_at.is_not(None), Job.finished_at.is_not(None)))
    for sid, start, end in jobs:
        seconds[sid] += max(0, (end - start).total_seconds())
    return {
        "timing": {"scripts": len(seconds), "priced": len(reported),
                   "reported_usd": sum(reported.values()) / len(reported) if reported else None, "mean_seconds": sum(seconds.values()) / len(seconds) if seconds else None},
        "calibration_scripts": [{"id": s.id, "anon_code": s.anon_code, "status": s.status,
                                 "blind_marks_entered": sum(1 for (sid, _c) in blind if sid == s.id)}
                                for s in calib_subs],
        "blind": {"overall": _stats(all_blind), "criteria": table(blind_pairs),
                  "largest_disagreements": sorted(disagreements, key=lambda d: -abs(d["ai"] - d["teacher"]))[:15]},
        "review": {"overall": _stats(all_review), "criteria": table(review_pairs)},
        "includes_demo_evaluations": any_mock,
        "note": "Statistics describe agreement with your own marks on these scripts; they are not a guarantee of "
                "accuracy on other scripts.",
    }


def criteria_for_blind_marking(exam: Exam) -> list[dict[str, Any]]:
    parent_ids = {q.parent_id for q in exam.questions if q.parent_id}
    out = []
    for q in exam.questions:
        if q.id in parent_ids:
            continue
        out.append({"question_id": q.id, "number": q.number, "text": q.text, "max_marks": q.max_marks,
                    "criteria": [{"id": c.id, "key": c.key, "title": c.title, "max_marks": c.max_marks,
                                  "description": c.description} for c in q.criteria]})
    return out


def question_lookup(db: Session, exam_id: str) -> dict[str, Question]:
    return {q.id: q for q in db.scalars(select(Question).where(Question.exam_id == exam_id))}
