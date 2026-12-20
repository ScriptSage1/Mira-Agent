"""Annotated-PDF generation.

* Works on a copy; the uploaded original is never written to.
* Every box corresponds to a criterion evaluation and an evidence location made of real
  segments. Criteria that are not satisfied get no box; they are listed on the summary page.
* Boxes are real PDF annotations (thin outline, very light fill) so the student's writing is
  never covered, and viewers can toggle them. A numbered tag sits beside each box.
* ``basis="ai"``: draft for teacher review (neutral styling for evidence needing attention).
  ``basis="final"``: teacher-approved marks; only verified evidence for credited criteria.
"""
from __future__ import annotations

from ..feedback import public_feedback

import pymupdf as fitz
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..models import (
    Annotation,
    AnnotatedDocument,
    CriterionEvaluation,
    Page,
    Question,
    QuestionEvaluation,
    Submission,
)
from ..storage import read_bytes, save_bytes
from .coords import NormBox, norm_to_display_rect, open_working_copy, pad

COLORS = {
    "satisfied": ((0.10, 0.55, 0.27), "#1a8c45"),
    "partial": ((0.85, 0.52, 0.02), "#d98505"),
    "review": ((0.35, 0.42, 0.60), "#596b99"),
}

LEGEND = [
    ("satisfied", "Green: criterion fully satisfied"),
    ("partial", "Amber: criterion partially satisfied"),
]


def _fmt(v: float) -> str:
    return f"{v:g}"


def _label_rect(page: fitz.Page, disp: fitz.Rect, text: str) -> fitz.Rect:
    w = 5.2 * len(text) + 8
    h = 11
    W, H = page.rect.width, page.rect.height
    # Prefer the left margin, then above the box, then inside its top-left corner.
    if disp.x0 - w - 3 >= 2:
        r = fitz.Rect(disp.x0 - w - 3, disp.y0, disp.x0 - 3, disp.y0 + h)
    elif disp.y0 - h - 2 >= 2:
        r = fitz.Rect(disp.x0, disp.y0 - h - 2, disp.x0 + w, disp.y0 - 2)
    else:
        r = fitz.Rect(disp.x0 + 1, disp.y0 + 1, disp.x0 + 1 + w, disp.y0 + 1 + h)
    if r.x1 > W - 2:
        r = fitz.Rect(W - 2 - w, r.y0, W - 2, r.y1)
    if r.y1 > H - 2:
        r = fitz.Rect(r.x0, H - 2 - h, r.x1, H - 2)
    return r


def _criterion_values(ce: CriterionEvaluation, basis: str) -> tuple[str, float]:
    if basis == "final":
        return ce.final_status, ce.final_marks
    return ce.ai_status, ce.ai_marks


def annotate_submission(db: Session, sub: Submission, basis: str, user_id: str | None = None) -> AnnotatedDocument:
    pages = {p.index: p for p in db.scalars(select(Page).where(Page.submission_id == sub.id))}
    corrections = {i: p.rotation_correction for i, p in pages.items() if p.rotation_correction}
    doc = open_working_copy(read_bytes(sub.file), corrections)
    qevals = list(db.scalars(
        select(QuestionEvaluation).join(Question, Question.id == QuestionEvaluation.question_id)
        .where(QuestionEvaluation.submission_id == sub.id, QuestionEvaluation.is_current.is_(True))
        .order_by(Question.order_index)))

    pending: list[dict] = []
    number = 0
    for qe in qevals:
        qnum = qe.question.number
        for ce in qe.criteria:
            status, marks = _criterion_values(ce, basis)
            if status not in ("satisfied", "partial"):
                continue
            needs_attention = basis == "ai" and (ce.ai_requires_review or qe.requires_review)
            for ev in ce.evidence:
                if basis == "final" and not (ev.verified or ev.added_by_teacher):
                    continue  # never show unverified locations to students
                if ev.page_index not in range(doc.page_count):
                    continue
                style = "review" if (needs_attention or not ev.verified) else status
                number += 1
                pending.append(dict(qe=qe, ce=ce, ev=ev, status=status, marks=marks, style=style, number=number,
                                    marker=f"{number}  Q{qnum}·{ce.criterion_key}  {_fmt(marks)}/{_fmt(ce.max_marks)}"))

    rows: list[dict] = []
    for item in pending:
        ev = item["ev"]
        page = doc[ev.page_index]
        box = pad(NormBox(ev.x, ev.y, ev.w, ev.h), 0.004, 0.003)
        disp = norm_to_display_rect(page, box)
        stroke, _ = COLORS[item["style"]]
        ce: CriterionEvaluation = item["ce"]
        # Outline only (no fill) so handwriting stays fully legible.
        annot = page.add_rect_annot(disp * page.derotation_matrix)
        annot.set_colors(stroke=stroke)
        # Thick solid outline, scaled to the page so it reads the same on A4 and on phone-photo pages.
        annot.set_border(width=max(2.5, page.rect.width / 260))
        reason = public_feedback(ce.final_reason) if basis == "final" else ce.ai_reason
        annot.set_info(title=f"Q{item['qe'].question.number} {ce.criterion_key}: {ce.criterion_title}",
                       content=(f"{item['status'].replace('_', ' ')}: {_fmt(item['marks'])}/{_fmt(ce.max_marks)}. "
                                f"{reason}")[:1000])
        annot.set_opacity(0.9)
        annot.update()
        lrect = _label_rect(page, disp, item["marker"])
        tag = page.add_freetext_annot(lrect * page.derotation_matrix, item["marker"], fontsize=7,
                                      rotate=page.rotation, text_color=stroke, fill_color=(1, 1, 1))
        tag.set_opacity(0.95)
        tag.update()
        rows.append(dict(criterion_evaluation_id=ce.id, evidence_id=ev.id,
                         marker=f"Q{item['qe'].question.number}·{ce.criterion_key}",
                         status=item["status"] if item["style"] != "review" else "review",
                         color=COLORS[item["style"]][1], page_index=ev.page_index,
                         x=box.x, y=box.y, w=box.w, h=box.h))

    _summary_page(doc, sub, qevals, basis)
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()

    stored = save_bytes(db, data, kind="annotated", original_name=f"annotated_{sub.anon_code}.pdf", created_by=user_id)
    old_ids = list(db.scalars(select(AnnotatedDocument.id).where(
        AnnotatedDocument.submission_id == sub.id, AnnotatedDocument.basis == basis)))
    if old_ids:
        db.execute(delete(Annotation).where(Annotation.annotated_document_id.in_(old_ids)))
        db.execute(update(AnnotatedDocument).where(AnnotatedDocument.id.in_(old_ids)).values(is_current=False))
    ad = AnnotatedDocument(submission_id=sub.id, file_id=stored.id, basis=basis, is_current=True)
    db.add(ad)
    db.flush()
    for r in rows:
        db.add(Annotation(submission_id=sub.id, annotated_document_id=ad.id, **r))
    db.flush()
    return ad


def _summary_page(doc: fitz.Document, sub: Submission, qevals: list[QuestionEvaluation], basis: str) -> None:
    """Append a marking summary (the original pages keep their order and content)."""
    first = doc[0].rect if doc.page_count else fitz.Rect(0, 0, 595, 842)
    width, height = (595, 842) if first.width > first.height else (first.width, first.height)
    page = doc.new_page(width=width, height=height)
    y = 48
    title = "Marking summary" + (" (draft for teacher review)" if basis == "ai" else "")
    page.insert_text((40, y), title, fontsize=15, fontname="helv", color=(0.1, 0.1, 0.15))
    y += 18
    total = sum((qe.final_score if basis == "final" else qe.ai_score) for qe in qevals)
    max_total = sum(qe.max_marks for qe in qevals)
    page.insert_text((40, y), f"Script {sub.anon_code}   Total: {_fmt(total)} / {_fmt(max_total)}", fontsize=10,
                     fontname="helv", color=(0.25, 0.25, 0.3))
    y += 16
    for key, text in LEGEND:
        stroke, _ = COLORS[key]
        page.draw_rect(fitz.Rect(40, y - 7, 52, y + 2), color=stroke, fill=stroke, fill_opacity=0.25, width=1)
        page.insert_text((58, y), text, fontsize=8.5, fontname="helv", color=(0.2, 0.2, 0.25))
        y += 12
    if basis == "ai":
        stroke, _ = COLORS["review"]
        page.draw_rect(fitz.Rect(40, y - 7, 52, y + 2), color=stroke, width=1.5)
        page.insert_text((58, y), "Blue-grey: evidence that needs teacher attention", fontsize=8.5,
                         fontname="helv", color=(0.2, 0.2, 0.25))
        y += 12
    page.insert_text((40, y), "Criteria that were not satisfied have no box on the answer sheet; they are listed below.",
                     fontsize=8.5, fontname="helv", color=(0.35, 0.35, 0.4))
    y += 18
    for qe in qevals:
        score = qe.final_score if basis == "final" else qe.ai_score
        if y > height - 60:
            page = doc.new_page(width=width, height=height)
            y = 48
        page.insert_text((40, y), f"Question {qe.question.number}: {_fmt(score)} / {_fmt(qe.max_marks)}",
                         fontsize=10.5, fontname="hebo", color=(0.1, 0.1, 0.15))
        y += 14
        for ce in qe.criteria:
            status, marks = _criterion_values(ce, basis)
            line = f"{ce.criterion_key}  {ce.criterion_title}  |  {status.replace('_', ' ')}  {_fmt(marks)}/{_fmt(ce.max_marks)}"
            color = {"satisfied": COLORS["satisfied"][0], "partial": COLORS["partial"][0]}.get(status, (0.45, 0.2, 0.2))
            if y > height - 40:
                page = doc.new_page(width=width, height=height)
                y = 48
            rect = fitz.Rect(52, y - 9, width - 40, y + 20)
            rc = page.insert_textbox(rect, line, fontsize=8.5, fontname="helv", color=color)
            y += 12 if rc >= 0 and rc > 10 else 22
        y += 6
