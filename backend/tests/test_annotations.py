"""Annotated PDFs: boxes are drawn where the cited evidence actually is, on upright and rotated pages."""
from __future__ import annotations

import numpy as np
import pymupdf as fitz
import pytest
from sqlalchemy import select

from app.demo import sample_docs as sd
from app.jobs import queue
from app.jobs.worker import drain
from app.models import (
    AnnotatedDocument,
    Annotation,
    CriterionEvaluation,
    EvidenceLocation,
    JobStage,
    Page,
    StoredFile,
    Submission,
)
from app.storage import read_bytes
from tests.conftest import keyword_evaluator
from tests.helpers import make_exam, make_user, upload

ORDER = ["1", "2a", "2b", "3", "4"]
KEYWORDS = {"C1": ("LIFO", "satisfied"), "C2": ("FIFO", "partial"), "C3": ("printer", "satisfied")}


def _hex(c: str) -> np.ndarray:
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], dtype=float)


def _evaluated(db, scripted, pdf: bytes):
    scripted({"evaluate_question": keyword_evaluator(KEYWORDS)})
    t = make_user(db)
    exam = make_exam(db, t)
    upload(db, exam, t, [("22CS001.pdf", pdf)])
    sub = db.scalar(select(Submission))
    queue.enqueue(db, sub, JobStage.preprocess.value)
    db.commit()
    drain()
    db.expire_all()
    return db.get(Submission, sub.id)


@pytest.mark.parametrize("rotate", [None, 0])
def test_boxes_cover_cited_text_and_are_drawn_in_place(db, scripted, rotate):
    sub = _evaluated(db, scripted, sd.typed_script("22CS001", "A", sd.STRONG, ORDER, rotate_page=rotate))
    ad = db.scalar(select(AnnotatedDocument).where(AnnotatedDocument.submission_id == sub.id,
                                                   AnnotatedDocument.is_current.is_(True)))
    anns = list(db.scalars(select(Annotation).where(Annotation.annotated_document_id == ad.id)))
    assert anns, "expected annotations for satisfied criteria"
    annotated = fitz.open(stream=read_bytes(db.get(StoredFile, ad.file_id)), filetype="pdf")
    original = fitz.open(stream=read_bytes(sub.file), filetype="pdf")
    # the annotated copy has the original pages plus a summary page; the original file is unchanged
    assert annotated.page_count == original.page_count + 1
    assert original[0].first_annot is None
    if rotate is not None:
        pg = db.scalar(select(Page).where(Page.submission_id == sub.id, Page.index == rotate))
        assert (pg.pdf_rotation + pg.rotation_correction) % 360 == 0, "rotated page should be corrected upright"
        assert original[rotate].rotation == 90  # original untouched

    checked = 0
    for a in anns:
        ce = db.get(CriterionEvaluation, a.criterion_evaluation_id)
        ev = db.get(EvidenceLocation, a.evidence_id)
        assert ev.verified and ce.ai_status in ("satisfied", "partial")
        page = annotated[a.page_index]
        W, H = page.rect.width, page.rect.height  # displayed (post-correction) size
        # 1) the cited text lies inside the box
        needle = " ".join(ev.excerpt.split()[:4])
        hits = [r * page.rotation_matrix for r in page.search_for(needle)]
        assert hits, f"excerpt {needle!r} not found on page {a.page_index}"
        inside = [h for h in hits if h.x0 / W >= a.x - 0.01 and h.y0 / H >= a.y - 0.01
                  and h.x1 / W <= a.x + a.w + 0.01 and h.y1 / H <= a.y + a.h + 0.01]
        assert inside, f"box {a.marker} {(a.x, a.y, a.w, a.h)} does not contain {needle!r} at {hits[0]}"
        # 2) the rendered annotation is drawn at that box, in the status colour
        pix = page.get_pixmap(dpi=100, annots=True)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].astype(float)
        col = _hex(a.color)
        ys = int((a.y + a.h / 2) * pix.height)
        for x_edge in (a.x, a.x + a.w):
            xs = int(x_edge * pix.width)
            win = img[max(0, ys - 3):ys + 4, max(0, xs - 3):xs + 4]
            assert (np.abs(win - col).sum(axis=2) < 90).any(), f"{a.marker}: no {a.color} stroke at x={x_edge:.3f}"
        checked += 1
    assert checked >= 3
    # 3) colours follow the status rules, and no box was produced for unsatisfied criteria
    statuses = {(a.status, a.color) for a in anns}
    assert statuses <= {("satisfied", "#1a8c45"), ("partial", "#d98505"), ("review", "#596b99")}
    unsatisfied = db.scalars(select(CriterionEvaluation.id).where(CriterionEvaluation.ai_status == "not_satisfied")).all()
    assert not {a.criterion_evaluation_id for a in anns} & set(unsatisfied)
