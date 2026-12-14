"""Answering rules: "answer any N questions" and alternatives ("1 OR 2").

Rules apply to main questions (questions without a parent). A main question's score is the sum of
its parts. Within a choice group only the student's better question counts; then, if the exam
says "answer any N", only the best N remaining choices count. Picking the best is the student's
most favourable reading, which is the usual practice when a student answers more than required.
"""
from __future__ import annotations

from typing import Iterable

from ..models import Exam, Question


def main_questions(exam: Exam) -> list[Question]:
    return sorted((q for q in exam.questions if q.parent_id is None), key=lambda q: q.order_index)


def main_of(q: Question, by_id: dict[str, Question]) -> Question:
    while q.parent_id and q.parent_id in by_id:
        q = by_id[q.parent_id]
    return q


def has_rules(exam: Exam) -> bool:
    return bool(exam.answer_count) or any(q.choice_group for q in main_questions(exam))


def counted(exam: Exam, score: dict[str, float]) -> set[str]:
    """Ids of the main questions that count, given each main question's score."""
    mains = main_questions(exam)
    order = {q.id: i for i, q in enumerate(mains)}
    best_by_group: dict[str, Question] = {}
    units: list[Question] = []
    for q in mains:
        if not q.choice_group:
            units.append(q)
            continue
        cur = best_by_group.get(q.choice_group)
        if cur is None or score.get(q.id, 0.0) > score.get(cur.id, 0.0):
            best_by_group[q.choice_group] = q
    units += best_by_group.values()
    units.sort(key=lambda q: (-score.get(q.id, 0.0), order[q.id]))
    if exam.answer_count:
        units = units[:exam.answer_count]
    return {q.id for q in units}


def max_achievable(exam: Exam) -> float:
    """The most a student can score under the rules (every counted question answered perfectly)."""
    marks = {q.id: q.max_marks for q in main_questions(exam)}
    return sum(marks[i] for i in counted(exam, marks))


def choices(exam: Exam) -> int:
    """How many independent choices the paper offers (a choice group is one choice)."""
    mains = main_questions(exam)
    return len([q for q in mains if not q.choice_group]) + len({q.choice_group for q in mains if q.choice_group})


def groups(exam: Exam) -> list[list[str]]:
    out: dict[str, list[str]] = {}
    for q in main_questions(exam):
        if q.choice_group:
            out.setdefault(q.choice_group, []).append(q.number)
    return list(out.values())


def describe(exam: Exam) -> str:
    parts = []
    if exam.answer_count:
        n = choices(exam)
        parts.append(f"best {exam.answer_count} of {n} count" if exam.answer_count < n
                     else f"answer any {exam.answer_count}")
    gs = groups(exam)
    if gs:
        parts.append("alternatives " + ", ".join(" or ".join(g) for g in gs))
    return "; ".join(parts)


def set_rules(exam: Exam, answer_count: int | None, choice_groups: Iterable[Iterable[str]]) -> None:
    """Replace the exam's rules. Unknown question numbers are ignored."""
    by_num = {q.number.strip().lower(): q for q in main_questions(exam)}
    for q in by_num.values():
        q.choice_group = None
    for g in choice_groups:
        qs = [by_num[n] for n in (str(x).strip().lower() for x in g) if n in by_num]
        qs = [q for q in qs if q.choice_group is None]
        if len(qs) >= 2:
            label = "/".join(q.number for q in qs)[:64]
            for q in qs:
                q.choice_group = label
    exam.answer_count = int(answer_count) if answer_count else None
