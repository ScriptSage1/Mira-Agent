"""ORM models.

Conventions
* AI-produced values live in ``ai_*`` columns and are never modified after creation.
* Teacher-controlled values live in ``final_*`` columns; every change is also recorded in
  ``Override`` and ``AuditLog`` rows.
* Locations use the normalised displayed-page convention from ``pipeline/coords.py``.
"""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class Role(str, enum.Enum):
    teacher = "teacher"
    student = "student"
    admin = "admin"


class SubmissionStatus(str, enum.Enum):
    uploaded = "uploaded"              # stored, nothing queued yet
    queued = "queued"                  # a pipeline job is waiting
    processing = "processing"          # a pipeline stage is running
    needs_attention = "needs_attention"  # document problem; teacher must act before evaluation
    evaluated = "evaluated"            # AI proposal ready, nothing flagged
    needs_review = "needs_review"      # AI proposal ready, at least one flag
    approved = "approved"              # teacher approved final marks
    published = "published"            # released to the student
    failed = "failed"                  # a stage exhausted its retries


class JobStage(str, enum.Enum):
    preprocess = "preprocess"
    identify = "identify"
    evaluate = "evaluate"
    annotate = "annotate"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"          # exhausted retries; needs a manual retry
    cancelled = "cancelled"


# ---------------------------------------------------------------- users & auth


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    student_profile: Mapped[Optional["Student"]] = relationship(back_populates="user", uselist=False)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = relationship()


class Student(Base):
    """A student record (roster entry). May be linked to a login account."""

    __tablename__ = "students"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    roll_number: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    program: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[Optional[User]] = relationship(back_populates="student_profile")


# ---------------------------------------------------------------- files


class StoredFile(Base):
    __tablename__ = "stored_files"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(32))  # question_paper | script | annotated
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100), default="application/pdf")
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    created_by: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------- exams, questions, rubric


class Exam(Base):
    __tablename__ = "exams"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255), default="")
    course: Mapped[str] = mapped_column(String(255), default="")
    semester: Mapped[str] = mapped_column(String(64), default="")
    exam_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    max_marks: Mapped[float] = mapped_column(Float, default=0)
    instructions: Mapped[str] = mapped_column(Text, default="")
    # Smallest mark increment the teacher allows (e.g. 0.5 or 0.25).
    mark_step: Mapped[float] = mapped_column(Float, default=0.5)
    question_paper_file_id: Mapped[Optional[str]] = mapped_column(ForeignKey("stored_files.id"), nullable=True)
    question_paper_text: Mapped[str] = mapped_column(Text, default="")
    # The teacher's marking scheme ("rule sheet"), read into draft rubrics on request.
    marking_scheme_file_id: Mapped[Optional[str]] = mapped_column(ForeignKey("stored_files.id"), nullable=True)
    # "Answer any N questions": only the student's best N main questions count. None = all count.
    answer_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    processing_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    retention_days: Mapped[int] = mapped_column(Integer, default=365)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    questions: Mapped[list["Question"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan", order_by="Question.order_index")
    enrollments: Mapped[list["ExamEnrollment"]] = relationship(cascade="all, delete-orphan")


class ExamEnrollment(Base):
    __tablename__ = "exam_enrollments"
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), primary_key=True)
    student: Mapped[Student] = relationship()


class Question(Base):
    """A question or sub-question. Rubrics attach to leaf questions (no children)."""

    __tablename__ = "questions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[Optional[str]] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), nullable=True)
    number: Mapped[str] = mapped_column(String(32))  # "1", "2a", "3(ii)"
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    max_marks: Mapped[float] = mapped_column(Float, default=0)
    question_type: Mapped[str] = mapped_column(String(32), default="descriptive")
    instructions: Mapped[str] = mapped_column(Text, default="")
    # Main questions with the same label are alternatives ("1 OR 2"): only the better one counts.
    choice_group: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # Hash of everything the evaluation depends on; changes mark evaluations stale.
    rubric_hash: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    exam: Mapped[Exam] = relationship(back_populates="questions")
    criteria: Mapped[list["RubricCriterion"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="RubricCriterion.order_index")
    penalties: Mapped[list["RubricPenalty"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="RubricPenalty.order_index")


class RubricCriterion(Base):
    __tablename__ = "rubric_criteria"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(16))  # "C1" — stable label shown to model and teacher
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    max_marks: Mapped[float] = mapped_column(Float)
    full_credit: Mapped[str] = mapped_column(Text, default="")
    # [{"condition": str, "marks": float}]
    partial_rules: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    alternatives: Mapped[str] = mapped_column(Text, default="")
    common_mistakes: Mapped[str] = mapped_column(Text, default="")
    instructions: Mapped[str] = mapped_column(Text, default="")

    question: Mapped[Question] = relationship(back_populates="criteria")

    __table_args__ = (UniqueConstraint("question_id", "key", name="uq_criterion_key"),)


class RubricPenalty(Base):
    """Optional teacher-defined deduction that may be applied once per answer."""

    __tablename__ = "rubric_penalties"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(16))  # "D1"
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text)
    marks: Mapped[float] = mapped_column(Float)

    question: Mapped[Question] = relationship(back_populates="penalties")


class RubricTemplate(Base):
    __tablename__ = "rubric_templates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    question_type: Mapped[str] = mapped_column(String(32), default="descriptive")
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    penalties: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- submissions & documents


class Submission(Base):
    __tablename__ = "submissions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[Optional[str]] = mapped_column(ForeignKey("students.id", ondelete="SET NULL"), nullable=True)
    # Anonymous label used in every model request instead of the student's identity.
    anon_code: Mapped[str] = mapped_column(String(16))
    file_id: Mapped[str] = mapped_column(ForeignKey("stored_files.id"))
    original_filename: Mapped[str] = mapped_column(String(255))
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default=SubmissionStatus.uploaded.value, index=True)
    # [{"code": str, "severity": "info|warning|blocking", "message": str, "page": int|None}]
    flags: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    document_report: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_calibration: Mapped[bool] = mapped_column(Boolean, default=False)
    attention_acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    total_ai: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total_final: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    approved_by: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_by: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    exam: Mapped[Exam] = relationship()
    student: Mapped[Optional[Student]] = relationship()
    file: Mapped[StoredFile] = relationship(foreign_keys=[file_id])
    pages: Mapped[list["Page"]] = relationship(cascade="all, delete-orphan", order_by="Page.index")

    __table_args__ = (
        UniqueConstraint("exam_id", "anon_code", name="uq_submission_anon"),
        # A student can hold only one script per exam; prevents duplicate marks.
        # (NULL student ids are distinct in SQLite and Postgres unique indexes.)
        UniqueConstraint("exam_id", "student_id", name="uq_submission_student"),
    )


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    index: Mapped[int] = mapped_column(Integer)  # 0-based
    # Displayed-frame size in PDF points (after rotation correction).
    width: Mapped[float] = mapped_column(Float)
    height: Mapped[float] = mapped_column(Float)
    pdf_rotation: Mapped[int] = mapped_column(Integer, default=0)
    rotation_correction: Mapped[int] = mapped_column(Integer, default=0)
    skew_degrees: Mapped[float] = mapped_column(Float, default=0.0)
    text_source: Mapped[str] = mapped_column(String(24), default="none")  # text_layer|ocr_model|ocr_tesseract|none
    is_blank: Mapped[bool] = mapped_column(Boolean, default=False)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)  # teacher excluded (e.g. cover page)
    quality: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (UniqueConstraint("submission_id", "index", name="uq_page_index"),)


class Segment(Base):
    """A located piece of content: a text line, figure, equation or table region."""

    __tablename__ = "segments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(24))  # "p1-s3" (1-based page number for readability)
    page_index: Mapped[int] = mapped_column(Integer)
    order_index: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16), default="text")  # text|figure|equation|table|crossed_out
    text: Mapped[str] = mapped_column(Text, default="")
    x: Mapped[float] = mapped_column(Float)
    y: Mapped[float] = mapped_column(Float)
    w: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(24))  # text_layer|ocr_model|ocr_tesseract|layout_only
    legible: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (UniqueConstraint("submission_id", "key", name="uq_segment_key"),)


class QuestionAssignment(Base):
    """Which segments make up the answer to a question (Stage B output)."""

    __tablename__ = "question_assignments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    segment_keys: Mapped[list[str]] = mapped_column(JSON, default=list)
    method: Mapped[str] = mapped_column(String(16))  # heuristic|model|teacher
    confidence: Mapped[str] = mapped_column(String(8), default="high")  # high|medium|low
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (UniqueConstraint("submission_id", "question_id", name="uq_assignment"),)


# ---------------------------------------------------------------- evaluation


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # calibration|full|reevaluation|retry
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    submission_count: Mapped[int] = mapped_column(Integer, default=0)


class QuestionEvaluation(Base):
    __tablename__ = "question_evaluations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[Optional[str]] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="SET NULL"), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    rubric_hash: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    max_marks: Mapped[float] = mapped_column(Float)
    answer_state: Mapped[str] = mapped_column(String(24))
    ai_score: Mapped[float] = mapped_column(Float)
    ai_feedback: Mapped[str] = mapped_column(Text, default="")
    ai_output: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # validated model output (frozen)
    requires_review: Mapped[bool] = mapped_column(Boolean, default=False)
    review_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    final_score: Mapped[float] = mapped_column(Float)
    final_feedback: Mapped[str] = mapped_column(Text, default="")   # student-facing
    teacher_note: Mapped[str] = mapped_column(Text, default="")     # private, never released
    teacher_edited: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    criteria: Mapped[list["CriterionEvaluation"]] = relationship(
        back_populates="question_evaluation", cascade="all, delete-orphan", order_by="CriterionEvaluation.order_index")
    penalties: Mapped[list["PenaltyEvaluation"]] = relationship(cascade="all, delete-orphan")
    question: Mapped[Question] = relationship()

    __table_args__ = (
        # Exactly one current evaluation per (script, question): duplicate-evaluation guard.
        Index("uq_current_question_eval", "submission_id", "question_id", unique=True,
              sqlite_where=(is_current == true()), postgresql_where=(is_current == true())),
    )


class CriterionEvaluation(Base):
    __tablename__ = "criterion_evaluations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    question_evaluation_id: Mapped[str] = mapped_column(
        ForeignKey("question_evaluations.id", ondelete="CASCADE"), index=True)
    criterion_id: Mapped[Optional[str]] = mapped_column(ForeignKey("rubric_criteria.id", ondelete="SET NULL"), nullable=True)
    criterion_key: Mapped[str] = mapped_column(String(16))
    criterion_title: Mapped[str] = mapped_column(String(255))
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    max_marks: Mapped[float] = mapped_column(Float)
    # AI proposal (immutable)
    ai_status: Mapped[str] = mapped_column(String(24))  # satisfied|partial|not_satisfied|unreadable|cannot_determine
    ai_marks: Mapped[float] = mapped_column(Float)
    ai_reason: Mapped[str] = mapped_column(Text, default="")
    ai_partial_rule: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ai_requires_review: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_review_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Teacher-controlled
    final_status: Mapped[str] = mapped_column(String(24))
    final_marks: Mapped[float] = mapped_column(Float)
    final_reason: Mapped[str] = mapped_column(Text, default="")
    teacher_comment: Mapped[str] = mapped_column(Text, default="")
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)
    overridden_by: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    overridden_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    question_evaluation: Mapped[QuestionEvaluation] = relationship(back_populates="criteria")
    evidence: Mapped[list["EvidenceLocation"]] = relationship(cascade="all, delete-orphan")


class EvidenceLocation(Base):
    __tablename__ = "evidence_locations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    criterion_evaluation_id: Mapped[str] = mapped_column(
        ForeignKey("criterion_evaluations.id", ondelete="CASCADE"), index=True)
    page_index: Mapped[int] = mapped_column(Integer)
    x: Mapped[float] = mapped_column(Float)
    y: Mapped[float] = mapped_column(Float)
    w: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)
    segment_keys: Mapped[list[str]] = mapped_column(JSON, default=list)
    excerpt: Mapped[str] = mapped_column(Text, default="")
    # True when the model's quoted excerpt matches the cited segments' text.
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    added_by_teacher: Mapped[bool] = mapped_column(Boolean, default=False)


class PenaltyEvaluation(Base):
    __tablename__ = "penalty_evaluations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    question_evaluation_id: Mapped[str] = mapped_column(
        ForeignKey("question_evaluations.id", ondelete="CASCADE"), index=True)
    penalty_key: Mapped[str] = mapped_column(String(16))
    description: Mapped[str] = mapped_column(Text, default="")
    max_marks: Mapped[float] = mapped_column(Float)
    ai_applied: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_marks: Mapped[float] = mapped_column(Float, default=0)
    ai_reason: Mapped[str] = mapped_column(Text, default="")
    final_applied: Mapped[bool] = mapped_column(Boolean, default=False)
    final_marks: Mapped[float] = mapped_column(Float, default=0)


class Override(Base):
    """One teacher change to an AI-proposed value."""

    __tablename__ = "overrides"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    question_evaluation_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("question_evaluations.id", ondelete="CASCADE"), nullable=True)
    criterion_evaluation_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("criterion_evaluations.id", ondelete="CASCADE"), nullable=True)
    field: Mapped[str] = mapped_column(String(32))
    old_value: Mapped[Any] = mapped_column(JSON)
    new_value: Mapped[Any] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user: Mapped[User] = relationship()


class Annotation(Base):
    """A box drawn on the annotated PDF (and shown in the interactive viewer)."""

    __tablename__ = "annotations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    annotated_document_id: Mapped[str] = mapped_column(ForeignKey("annotated_documents.id", ondelete="CASCADE"), index=True)
    criterion_evaluation_id: Mapped[str] = mapped_column(ForeignKey("criterion_evaluations.id", ondelete="CASCADE"))
    evidence_id: Mapped[str] = mapped_column(ForeignKey("evidence_locations.id", ondelete="CASCADE"))
    marker: Mapped[str] = mapped_column(String(24))  # "Q1·C2"
    status: Mapped[str] = mapped_column(String(24))
    color: Mapped[str] = mapped_column(String(16))
    page_index: Mapped[int] = mapped_column(Integer)
    x: Mapped[float] = mapped_column(Float)
    y: Mapped[float] = mapped_column(Float)
    w: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)


class AnnotatedDocument(Base):
    __tablename__ = "annotated_documents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[str] = mapped_column(ForeignKey("stored_files.id"))
    basis: Mapped[str] = mapped_column(String(16))  # "ai" (draft for review) | "final" (approved marks)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CalibrationMark(Base):
    """Blind manual marks a teacher enters on calibration scripts to compare with the AI."""

    __tablename__ = "calibration_marks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    criterion_id: Mapped[str] = mapped_column(ForeignKey("rubric_criteria.id", ondelete="CASCADE"))
    marks: Mapped[float] = mapped_column(Float)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (UniqueConstraint("submission_id", "criterion_id", name="uq_calibration_mark"),)


class PublishedResult(Base):
    """Frozen, student-facing snapshot. Students only ever read this table."""

    __tablename__ = "published_results"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), unique=True)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    total: Mapped[float] = mapped_column(Float)
    max_total: Mapped[float] = mapped_column(Float)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    annotated_file_id: Mapped[Optional[str]] = mapped_column(ForeignKey("stored_files.id"), nullable=True)
    published_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    withdrawn: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------------------------------------------------------- jobs & audit


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    exam_id: Mapped[str] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default=JobStatus.queued.value, index=True)
    # Unique while active: stops the same stage being queued twice for a script.
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=4)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    locked_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class JobLog(Base):
    __tablename__ = "job_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    level: Mapped[str] = mapped_column(String(8), default="info")
    message: Mapped[str] = mapped_column(Text)  # never contains student answer text


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str] = mapped_column(String(64))
    exam_id: Mapped[Optional[str]] = mapped_column(String(32), index=True, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
