"""Pages and answers of one script go to the model in parallel, with the same result as one at a time."""
from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import asdict

import fitz
import pytest
from sqlalchemy import select

from app.ai.parallel import map_in_order
from app.ai.providers.base import TransientModelError
from app.demo import sample_docs as sd
from app.models import QuestionEvaluation, Submission
from app.pipeline.identify import identify_submission
from app.pipeline.preprocess import analyse_document, preprocess_submission
from app.services.evaluation import evaluate_submission
from tests.conftest import ScriptedProvider, keyword_evaluator
from tests.helpers import make_exam, make_user, upload


class Counting(ScriptedProvider):
    """Records how many calls overlap."""

    def __init__(self, handlers, max_parallel, delay=0.05):
        super().__init__(handlers)
        self.delay = delay
        self.max_parallel, self.active, self.peak, self._lock = max_parallel, 0, 0, threading.Lock()

    def generate(self, request):
        with self._lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(self.delay)
            return super().generate(request)
        finally:
            with self._lock:
                self.active -= 1


def _scan(pages: int, rotate: int | None = None) -> bytes:
    one, _ = sd.scanned_script("X", "Y", sd.WEAK, ["1"], seed=4)
    src, doc = fitz.open(stream=one, filetype="pdf"), fitz.open()
    for i in range(pages):
        doc.insert_pdf(src, from_page=0, to_page=0)
        doc[-1].draw_rect(fitz.Rect(60, 700, 80 + 30 * i, 720), fill=(0, 0, 0))  # every page is different
    doc.new_page()  # blank
    return doc.tobytes()


def _ocr(req):
    n = req.payload["region_count"]
    page = next(p.text for p in req.parts if p.type == "text").split("is page ")[1].split(" ")[0]
    rotated = page == "2" and not seen.get("rotated")
    if rotated:
        seen["rotated"] = True
    return {"orientation": "rotated_180" if rotated else "upright", "page_notes": "", "regions": [
        {"region_number": i, "kind": "text", "transcription": f"page {page} line {i}", "legible": "yes"}
        for i in range(1, n + 1)]}


seen: dict = {}


def test_parallel_reading_gives_the_same_pages_and_flags():
    data, results = _scan(5), []
    for parallel in (1, 4):
        seen.clear()
        prov = Counting({"ocr_page": _ocr}, parallel, delay=0.5)  # longer than drawing one page
        drafts, flags, report = analyse_document(data, prov)
        results.append(([asdict(d) for d in drafts], [f.as_dict() for f in flags], report,
                        sorted(hashlib.sha256(repr(c.parts).encode()).hexdigest() for c in prov.calls)))
        assert prov.peak == 1 if parallel == 1 else 1 < prov.peak <= 4
    assert results[0] == results[1]  # including the exact images and text sent to the model
    drafts = results[0][0]
    assert drafts[1]["correction"] == 180 and drafts[5]["is_blank"]
    assert all(s["text"].startswith(f"page {d['index'] + 1} ") for d in drafts for s in d["segments"])


def test_parallel_evaluation_gives_the_same_marks(db):
    teacher = make_user(db)
    exam = make_exam(db, teacher)
    order = ["1", "2a", "2b", "3"]  # question 4 left out
    upload(db, exam, teacher, [("22CS001.pdf", sd.typed_script("22CS001", "A", sd.STRONG, order))])
    sub = db.scalar(select(Submission))
    results = []
    for parallel in (1, 4):
        prov = Counting({"evaluate_question": keyword_evaluator()}, parallel)
        preprocess_submission(db, sub, prov)
        identify_submission(db, sub, prov)
        db.commit()
        evaluate_submission(db, sub, prov, None)
        db.commit()
        rows = db.scalars(select(QuestionEvaluation).where(QuestionEvaluation.is_current.is_(True))).all()
        results.append({r.question_id: (r.ai_score, r.answer_state, r.ai_output, r.provider) for r in rows})
        assert prov.peak == 1 if parallel == 1 else 1 < prov.peak <= 4
    assert results[0] == results[1] and len(results[0]) == 5


def test_an_error_stops_the_rest():
    class P:
        max_parallel = 2

    started = []

    def fn(i):
        started.append(i)
        if i == 1:
            raise TransientModelError("busy")
        time.sleep(0.05)
        return i

    got = []
    with pytest.raises(TransientModelError):
        for r in map_in_order(P(), fn, range(20)):
            got.append(r)
    assert got == [0] and len(started) < 20
