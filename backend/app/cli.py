"""Command-line utilities.

    python -m app.cli init-db
    python -m app.cli create-user --email t@example.edu --name "T. Teacher" --role teacher
    python -m app.cli seed-demo          # demo teacher, student and the Software Engineering demo exam
    python -m app.cli purge-expired      # apply retention policies (schedule daily)
    python -m app.cli worker             # run background workers without the web server
"""
from __future__ import annotations

import argparse
import getpass
import sys
from datetime import date

from sqlalchemy import select

from .db import SessionLocal, create_all
from .models import Exam, ExamEnrollment, Question, Role, Student, User


def _create_user(db, email: str, name: str, role: str, password: str) -> User:
    from .security import hash_password

    u = db.scalar(select(User).where(User.email == email.lower()))
    if u:
        return u
    u = User(email=email.lower(), name=name, role=role, password_hash=hash_password(password))
    db.add(u)
    db.flush()
    return u


def seed_demo(with_scripts: bool = True) -> dict:
    """Demo teacher and student, and an exam built around a real handwritten answer sheet (app/demo/se_demo.py)."""
    from .demo import se_demo as demo
    from .services import rubric as rubric_svc
    from .services.qpaper import extract_text
    from .services.uploads import ingest
    from .storage import save_bytes

    create_all()
    db = SessionLocal()
    try:
        teacher = _create_user(db, "teacher@demo.mira-agent.local", "Dr. Priya Raman", Role.teacher.value, "teach-demo-1")
        roll, name, email = demo.STUDENT
        student = db.scalar(select(Student).where(Student.roll_number == roll))
        if student is None:
            user = _create_user(db, email, name, Role.student.value, "student-demo-1")
            student = Student(roll_number=roll, name=name, email=email, user_id=user.id, program="B.Tech CSE")
            db.add(student)
            db.flush()
        exam = db.scalar(select(Exam).where(Exam.owner_id == teacher.id, Exam.name == demo.EXAM["name"]))
        if exam is None:
            exam = Exam(owner_id=teacher.id, exam_date=date(2026, 11, 6), **demo.EXAM)
            db.add(exam)
            db.flush()
            qp = demo.question_paper_pdf()
            f = save_bytes(db, qp, kind="question_paper", original_name="SE301_question_paper_reconstructed.pdf",
                           created_by=teacher.id)
            exam.question_paper_file_id = f.id
            exam.question_paper_text = extract_text(qp)[0]
            by_num: dict[str, Question] = {}
            for order, (num, parent, text, marks, qtype) in enumerate(demo.QUESTIONS):
                q = Question(exam_id=exam.id, number=num, text=text, max_marks=marks, order_index=order,
                             parent_id=by_num[parent].id if parent else None, question_type=qtype)
                exam.questions.append(q)
                db.flush()
                by_num[num] = q
            for num, crits in demo.RUBRIC.items():
                rubric_svc.replace_rubric(db, by_num[num], crits, [])
            db.flush()
            rubric_svc.refresh_hashes(db, exam)
            db.add(ExamEnrollment(exam_id=exam.id, student_id=student.id))
            db.flush()
            script = with_scripts and demo.ANSWER_SHEET.exists()
            if script:
                # The file name carries the roll number, so the upload links to the student automatically.
                ingest(db, exam, [(f"{roll}_answer_sheet.pdf", demo.ANSWER_SHEET.read_bytes())], teacher)
        db.commit()
        return {"teacher": teacher.email, "student": email, "exam_id": exam.id,
                "missing_script": str(demo.ANSWER_SHEET) if with_scripts and not script else None}
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mira-agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    cu = sub.add_parser("create-user")
    cu.add_argument("--email", required=True)
    cu.add_argument("--name", required=True)
    cu.add_argument("--role", choices=[r.value for r in Role], default="teacher")
    sd = sub.add_parser("seed-demo")
    sd.add_argument("--no-scripts", action="store_true")
    sub.add_parser("purge-expired")
    sub.add_parser("worker")
    args = p.parse_args(argv)

    if args.cmd == "init-db":
        create_all()
        print("Database ready.")
    elif args.cmd == "create-user":
        create_all()
        pw = getpass.getpass("Password (min 8 characters): ")
        db = SessionLocal()
        u = _create_user(db, args.email, args.name, args.role, pw)
        db.commit()
        print(f"Created {u.role} {u.email}")
    elif args.cmd == "seed-demo":
        out = seed_demo(not args.no_scripts)
        print("Demo data ready.")
        print(f"  Teacher login: {out['teacher']} / teach-demo-1")
        print(f"  Student login: {out['student']} / student-demo-1")
        if out.get("missing_script"):
            print(f"  No answer sheet added: put a scanned answer sheet PDF at {out['missing_script']} and run seed-demo again,")
            print("  or upload one on the exam's Scripts tab (name it SE24001_<anything>.pdf to link it to the demo student).")
    elif args.cmd == "purge-expired":
        from .services.retention import purge_expired

        db = SessionLocal()
        n = purge_expired(db)
        db.commit()
        print(f"Deleted {n} file(s).")
    elif args.cmd == "worker":
        from .jobs.worker import WorkerPool

        create_all()
        pool = WorkerPool()
        pool.start()
        import time

        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pool.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
