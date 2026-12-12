"""Rubric validation, hashing and templates."""
from __future__ import annotations

from sqlalchemy import select

from app.models import Question
from app.services import rubric as rubric_svc
from tests.helpers import make_exam, make_user


def _q(db, num):
    return db.scalar(select(Question).where(Question.number == num))


def test_demo_rubric_is_valid(db):
    exam = make_exam(db, make_user(db), students=False)
    v = rubric_svc.validate_exam(exam)
    assert v["ready"], v


def test_validation_errors(db):
    exam = make_exam(db, make_user(db), students=False)
    q = _q(db, "4")
    rubric_svc.replace_rubric(db, q, [
        {"title": "A", "description": "x", "max_marks": 3,
         "partial_rules": [{"condition": "", "marks": 1}, {"condition": "some", "marks": 5}]},
        {"title": "", "description": "x", "max_marks": 1.3},
    ], [{"description": "", "marks": 0.5}])
    db.flush()
    errs = " | ".join(rubric_svc.validate_question(q, exam)["errors"])
    assert "more than the question's maximum" in errs  # 4.3 > 4
    assert "add a title" in errs
    assert "multiple of 0.5" in errs
    assert "has no condition" in errs
    assert "must be between 0 and 3" in errs
    assert "add a description" in errs
    assert not rubric_svc.validate_exam(exam)["ready"]


def test_criteria_below_maximum_is_a_warning_not_an_error(db):
    exam = make_exam(db, make_user(db), students=False)
    q = _q(db, "4")
    rubric_svc.replace_rubric(db, q, [{"title": "A", "description": "x", "max_marks": 3}], [])
    db.flush()
    v = rubric_svc.validate_question(q, exam)
    assert not v["errors"] and any("cannot reach full marks" in w for w in v["warnings"])


def test_subquestion_totals_checked(db):
    exam = make_exam(db, make_user(db), students=False)
    _q(db, "2a").max_marks = 5  # 5 + 2 > 6
    db.flush()
    assert any("Sub-questions total" in e for e in rubric_svc.validate_question(_q(db, "2"), exam)["errors"])


def test_hash_changes_only_with_rubric_content(db):
    exam = make_exam(db, make_user(db), students=False)
    q = _q(db, "1")
    h0 = rubric_svc.rubric_hash(q, exam)
    q.order_index += 10  # layout-only change
    assert rubric_svc.rubric_hash(q, exam) == h0
    q.criteria[0].description += " Must mention push/pop."
    assert rubric_svc.rubric_hash(q, exam) != h0


def test_rubric_reorder_keeps_unique_keys(db):
    exam = make_exam(db, make_user(db), students=False)
    q = _q(db, "1")
    crits = [{"title": c.title, "description": c.description, "max_marks": c.max_marks} for c in q.criteria]
    rubric_svc.replace_rubric(db, q, list(reversed(crits)), [])
    db.flush()
    assert [c.key for c in q.criteria] == ["C1", "C2", "C3"]
    assert q.criteria[0].title == crits[-1]["title"]
    tpl_crit, _ = rubric_svc.rubric_as_template(q)
    assert len(tpl_crit) == 3 and "id" not in tpl_crit[0] and "key" not in tpl_crit[0]
