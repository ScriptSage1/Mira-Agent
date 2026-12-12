"""Question-paper processing. Extracted questions are *drafts* for the teacher to review and edit."""
from __future__ import annotations

import re
from typing import Any

import pymupdf as fitz

from ..ai import harness
from ..ai.providers.base import ContentPart, ModelError, ModelProvider
from ..pipeline.render import png_bytes, render_page

_Q_START = re.compile(r"^\s*(?:Q(?:uestion)?\s*\.?\s*)?(\d{1,2})\s*[\.\):]\s*(.*)$", re.IGNORECASE)
_SUB_START = re.compile(r"^\s*\(?([a-h]|i{1,3}|iv|v|vi)\)\s*(.*)$", re.IGNORECASE)
_MARKS = re.compile(r"[\[\(]\s*(\d+(?:\.\d+)?)\s*(?:marks?|m|pts?|points?)?\s*[\]\)]\s*$", re.IGNORECASE)


def extract_text(data: bytes) -> tuple[str, int, bool]:
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        parts = [page.get_text("text", sort=True) for page in doc]
        text = "\n".join(parts).strip()
        return text, doc.page_count, len(text) >= 30
    finally:
        doc.close()


def _split_marks(text: str) -> tuple[str, float | None]:
    m = _MARKS.search(text)
    if m:
        return text[:m.start()].rstrip(), float(m.group(1))
    return text, None


def heuristic_questions(text: str) -> list[dict[str, Any]]:
    questions: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_sub: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _Q_START.match(line)
        if m and (current is None or int(m.group(1)) == int(current["number"]) + 1):
            body, marks = _split_marks(m.group(2))
            current = {"number": m.group(1), "parent_number": None, "text": body, "max_marks": marks,
                       "question_type": "descriptive"}
            questions.append(current)
            current_sub = None
            continue
        s = _SUB_START.match(line)
        if s and current is not None:
            body, marks = _split_marks(s.group(2))
            current_sub = {"number": f"{current['number']}{s.group(1).lower()}", "parent_number": current["number"],
                           "text": body, "max_marks": marks, "question_type": "descriptive"}
            questions.append(current_sub)
            continue
        target = current_sub or current
        if target is not None:
            target["text"] = (target["text"] + " " + line).strip()
    for q in questions:
        if q["max_marks"] is None:  # a mark label wrapped onto the next line, e.g. "[5\nmarks]"
            q["text"], q["max_marks"] = _split_marks(q["text"])
        low = q["text"].lower()
        if any(k in low for k in ("draw", "diagram", "sketch")):
            q["question_type"] = "diagram"
        elif any(k in low for k in ("program", "code", "function", "algorithm", "pseudocode")):
            q["question_type"] = "programming"
        elif any(k in low for k in ("solve", "calculate", "compute", "prove", "derive", "evaluate")):
            q["question_type"] = "mathematical"
    return questions


def extract_questions(data: bytes, provider: ModelProvider) -> dict[str, Any]:
    text, pages, has_text = extract_text(data)
    if not provider.is_mock:
        try:
            req = harness.build_question_paper_request(text if has_text else "(scanned paper: see images)")
            if not has_text and provider.supports_vision:
                doc = fitz.open(stream=data, filetype="pdf")
                imgs = [ContentPart("image", image_png=png_bytes(render_page(doc[i], 130))) for i in range(min(pages, 8))]
                doc.close()
                req.parts = imgs + req.parts
            resp = provider.generate(req)
            out = harness.schemas.QuestionPaperOut.model_validate(resp.data)
            return {"text": text, "method": "model", "questions": [q.model_dump() for q in out.questions],
                    "note": "Extracted automatically. Review every question before use."}
        except (ModelError, ValueError):
            pass
    if not has_text:
        return {"text": "", "method": "none", "questions": [],
                "note": "This question paper is a scan without a text layer. Enter the questions manually"
                        + ("." if provider.is_mock else " (automatic reading failed).")}
    return {"text": text, "method": "heuristic", "questions": heuristic_questions(text),
            "note": "Split by question numbers found in the text. Review every question before use."}
