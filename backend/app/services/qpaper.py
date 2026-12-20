"""Question-paper processing. Extracted questions are *drafts* for the teacher to review and edit."""
from __future__ import annotations

import re
from typing import Any

import pymupdf as fitz

from ..ai import harness
from ..ai.providers.base import ContentPart, ModelError, ModelProvider, PermanentModelError
from ..pipeline.render import png_bytes, render_page

_Q_START = re.compile(r"^\s*(?:Q(?:uestion)?\s*\.?\s*)?(\d{1,2})\s*[\.\):]\s*(.*)$", re.IGNORECASE)
_SUB_START = re.compile(r"^\s*\(?([a-h]|i{1,3}|iv|v|vi)\)\s*(.*)$", re.IGNORECASE)
_MARKS = re.compile(r"[\[\(]\s*(\d+(?:\.\d+)?)\s*(?:marks?|m|pts?|points?)?\s*[\]\)]\s*$", re.IGNORECASE)


_IMAGE_MAGIC = {b"\xff\xd8\xff": "jpeg", b"\x89PNG": "png", b"RIFF": "webp", b"II*\x00": "tiff", b"MM\x00*": "tiff"}


def as_pdf(data: bytes) -> bytes:
    """A PDF as it is, or a photo/scan (JPG, PNG, WebP, TIFF) wrapped into a one-page PDF.

    Phone photos often store their rotation in EXIF instead of the pixels; it is applied here so
    the page reads upright. Raises ValueError for anything else.
    """
    if data.startswith(b"%PDF"):
        return data
    if not any(data.startswith(m) for m in _IMAGE_MAGIC):
        raise ValueError("Upload a PDF or a photo (JPG, PNG, WebP or TIFF).")
    import io

    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as im:
            pages = []
            for i in range(getattr(im, "n_frames", 1)):  # multi-page TIFF scans
                im.seek(i)
                pages.append(ImageOps.exif_transpose(im).convert("RGB"))
    except Exception as e:  # noqa: BLE001 - any decoder failure means the image is unusable
        raise ValueError("The image could not be read.") from e
    out = io.BytesIO()
    # Page size from the pixel count at ~150 dpi keeps text a sensible size in the viewer.
    pages[0].save(out, "PDF", resolution=150.0, save_all=True, append_images=pages[1:])
    return out.getvalue()


def join_pdfs(parts: list[bytes]) -> bytes:
    """One PDF from several, pages in order. A single PDF passes through unchanged."""
    if len(parts) == 1:
        fitz.open(stream=parts[0], filetype="pdf").close()  # still check that it opens
        return parts[0]
    out = fitz.open()
    for b in parts:
        with fitz.open(stream=b, filetype="pdf") as d:
            out.insert_pdf(d)
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data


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


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10}
_ANSWER_ANY = re.compile(r"answer\s+any\s+(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")\b", re.IGNORECASE)
_OR_LINE = re.compile(r"^\s*[\(\[]?\s*or\s*[\)\]]?\s*$", re.IGNORECASE)


def heuristic_choice(text: str) -> tuple[int | None, list[list[str]]]:
    """'Answer any N' and main questions separated by an '(OR)' line."""
    m = _ANSWER_ANY.search(text)
    count = None
    if m:
        w = m.group(1).lower()
        count = int(w) if w.isdigit() else _NUMBER_WORDS[w]
    groups: list[list[str]] = []
    last_main: str | None = None
    pending_or = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _OR_LINE.match(line):
            pending_or = last_main is not None
            continue
        mq = _Q_START.match(line)
        if mq:
            num = mq.group(1)
            if pending_or and last_main is not None and num != last_main:
                for g in groups:
                    if last_main in g:
                        g.append(num)
                        break
                else:
                    groups.append([last_main, num])
            last_main = num
            pending_or = False
    return count, groups


def clean_choice(answer_count: Any, groups: Any, main_numbers: set[str]) -> tuple[int | None, list[list[str]]]:
    """Keep only groups of two or more known main questions, each question in one group."""
    count = int(answer_count) if isinstance(answer_count, (int, float)) and answer_count >= 1 else None
    seen: set[str] = set()
    out: list[list[str]] = []
    for g in groups or []:
        nums = [str(n).strip() for n in g if str(n).strip() in main_numbers and str(n).strip() not in seen]
        if len(nums) >= 2:
            out.append(nums)
            seen.update(nums)
    return count, out


def _main_numbers(questions: list[dict[str, Any]]) -> set[str]:
    return {str(q.get("parent_number") or q.get("number")).strip() for q in questions}


def extract_questions(data: bytes, provider: ModelProvider) -> dict[str, Any]:
    text, pages, has_text = extract_text(data)
    problem = ""
    if not provider.is_mock:
        try:
            req = harness.build_question_paper_request(text if has_text else "(scanned paper: see images)")
            if not has_text:
                if not provider.supports_vision:  # never ask a model about pages it can't see
                    raise PermanentModelError("The model in use can't read images.")
                doc = fitz.open(stream=data, filetype="pdf")
                imgs = [ContentPart("image", image_png=png_bytes(render_page(doc[i], 130))) for i in range(min(pages, 8))]
                doc.close()
                req.parts = imgs + req.parts
            resp = provider.generate(req)
            out = harness.schemas.QuestionPaperOut.model_validate(resp.data)
            qs = [q.model_dump() for q in out.questions]
            count, groups = clean_choice(out.answer_count, out.choice_groups, _main_numbers(qs))
            return {"text": text, "method": "model", "questions": qs, "answer_count": count,
                    "choice_groups": groups, "note": "Extracted automatically. Review every question before use."}
        except ModelError as e:
            problem = str(e)
        except ValueError:
            problem = "The model's answer was not usable."
    if not has_text:
        return {"text": "", "method": "none", "questions": [], "answer_count": None, "choice_groups": [],
                "note": "This question paper is a scan without a text layer. Enter the questions manually."
                        + (f" Automatic reading failed: {problem}" if problem else "")}
    qs = heuristic_questions(text)
    count, groups = clean_choice(*heuristic_choice(text), _main_numbers(qs))
    return {"text": text, "method": "heuristic", "questions": qs, "answer_count": count, "choice_groups": groups,
            "note": "Split by question numbers found in the text. Review every question before use."
                    + (f" Automatic reading failed: {problem}" if problem else "")}
