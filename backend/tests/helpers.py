"""Shared setup for tests: build an exam with the Data Structures rubric and upload scripts."""
from __future__ import annotations

from datetime import date

from app.demo import sample_docs as sd
from app.models import Exam, ExamEnrollment, Question, Role, Student, User
from app.security import hash_password
from app.services import rubric as rubric_svc
from app.services.uploads import ingest


def make_user(db, email="t@test.edu", role=Role.teacher.value, name="Teacher", password="password-123") -> User:
    u = User(email=email, name=name, role=role, password_hash=hash_password(password))
    db.add(u)
    db.flush()
    return u


def make_exam(db, teacher: User, *, students: bool = True) -> Exam:
    exam = Exam(owner_id=teacher.id, name="DS", subject="Data Structures", exam_date=date(2026, 11, 20), max_marks=20,
                mark_step=0.5, instructions="")
    db.add(exam)
    db.flush()
    by: dict[str, Question] = {}
    for i, (num, parent, text, marks) in enumerate(sd.QUESTION_PAPER):
        q = Question(exam_id=exam.id, number=num, text=text, max_marks=marks, order_index=i,
                     parent_id=by[parent].id if parent else None)
        exam.questions.append(q)
        db.flush()
        by[num] = q
    for num, crits in sd.RUBRIC.items():
        rubric_svc.replace_rubric(db, by[num], crits, [])
    db.flush()
    rubric_svc.refresh_hashes(db, exam)
    if students:
        for i, (roll, name, email) in enumerate(sd.STUDENTS):
            u = make_user(db, email=email, role=Role.student.value, name=name, password=f"student-pass-{i}")
            st = Student(roll_number=roll, name=name, email=email, user_id=u.id)
            db.add(st)
            db.flush()
            db.add(ExamEnrollment(exam_id=exam.id, student_id=st.id))
    db.commit()
    return exam


def upload(db, exam: Exam, teacher: User, files: list[tuple[str, bytes]]):
    res = ingest(db, exam, files, teacher)
    db.commit()
    return res
