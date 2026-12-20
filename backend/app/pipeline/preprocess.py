"""Stage A — document validation and preprocessing.

Produces ``Page`` rows (size, rotation, quality) and ``Segment`` rows (located content) for a
script. The original PDF bytes are never modified: rotation corrections are recorded and applied
to in-memory working copies only.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from typing import Any

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..ai import harness
from ..ai.parallel import map_in_order
from ..ai.providers.base import ModelOutputError, ModelProvider, PermanentModelError
from ..config import settings
from ..models import Page, QuestionAssignment, Segment, Submission
from ..storage import read_bytes
from .coords import NormBox, apply_rotation_correction, pixel_box_to_norm, unrotated_rect_to_norm
from .layout import Region, analyse_page_image, binarize, resized_size, segment_lines, to_gray
from .render import png_bytes, render_page

log = logging.getLogger(__name__)

IDENTITY_RE = re.compile(r"\b(name|roll\s*(no|number|#)?|reg(istration)?\.?\s*(no|number)?|student\s*id|usn|"
                         r"enrol?l?ment|candidate|signature|invigilator)\b", re.IGNORECASE)

OCR_ORIENTATION_TO_CORRECTION = {
    "upright": 0, "rotated_90_clockwise": 270, "rotated_180": 180, "rotated_90_counterclockwise": 90}


@dataclass
class Flag:
    code: str
    severity: str  # info | warning | blocking
    message: str
    page: int | None = None  # 1-based for display

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "severity": self.severity, "message": self.message, "page": self.page}


@dataclass
class SegmentDraft:
    page_index: int
    kind: str
    text: str
    box: NormBox
    source: str
    legible: bool = True


@dataclass
class PageDraft:
    index: int
    width: float
    height: float
    pdf_rotation: int
    correction: int = 0
    skew: float = 0.0
    text_source: str = "none"
    is_blank: bool = False
    quality: dict[str, Any] = field(default_factory=dict)
    segments: list[SegmentDraft] = field(default_factory=list)


class DocumentRejected(Exception):
    def __init__(self, flag: Flag):
        super().__init__(flag.message)
        self.flag = flag


# ---------------------------------------------------------------- validation


def open_and_validate(data: bytes) -> fitz.Document:
    if not data.startswith(b"%PDF"):
        raise DocumentRejected(Flag("not_pdf", "blocking", "The file is not a PDF."))
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        raise DocumentRejected(Flag("unreadable_pdf", "blocking", "The PDF is corrupted and cannot be opened."))
    if doc.needs_pass:
        raise DocumentRejected(Flag("encrypted_pdf", "blocking", "The PDF is password-protected."))
    if doc.page_count == 0:
        raise DocumentRejected(Flag("empty_pdf", "blocking", "The PDF has no pages."))
    if doc.page_count > settings.max_pages_per_script:
        raise DocumentRejected(Flag("too_many_pages", "blocking",
                                    f"The PDF has {doc.page_count} pages (limit {settings.max_pages_per_script})."))
    return doc


def quick_inspect(data: bytes) -> dict[str, Any]:
    """Cheap checks at upload time (page count, readability)."""
    try:
        doc = open_and_validate(data)
    except DocumentRejected as e:
        return {"ok": False, "flag": e.flag.as_dict(), "page_count": 0}
    try:
        n = doc.page_count
        # Sample only the first pages. An image-only cover is common.
        try:
            sample_has_text = any(doc[i].get_text("text").strip() for i in range(min(3, n)))
        except (RuntimeError, ValueError):
            sample_has_text = None
        return {"ok": True, "page_count": n, "sample_has_text": sample_has_text}
    finally:
        doc.close()


# ---------------------------------------------------------------- text-layer pages


def _text_direction_correction(page: fitz.Page) -> int:
    counts = {0: 0, 90: 0, 180: 0, 270: 0}
    rot = page.rotation_matrix
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            dx, dy = line["dir"]
            # direction in the displayed frame (rotation only, no translation)
            ddx = dx * rot.a + dy * rot.c
            ddy = dx * rot.b + dy * rot.d
            n = sum(len(s["text"].strip()) for s in line["spans"])
            if abs(ddx) >= abs(ddy):
                counts[0 if ddx > 0 else 180] += n
            else:
                counts[270 if ddy > 0 else 90] += n
    total = sum(counts.values())
    if not total:
        return 0
    best = max(counts, key=counts.get)
    return best if best != 0 and counts[best] >= 0.7 * total else 0


def _text_layer_segments(page: fitz.Page, page_index: int) -> list[SegmentDraft]:
    segs: list[SegmentDraft] = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        for line in b.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if not text:
                continue
            box = unrotated_rect_to_norm(page, line["bbox"])
            if box.w <= 0 or box.h <= 0:
                continue
            kind = "equation" if _looks_like_equation(text) else "text"
            segs.append(SegmentDraft(page_index, kind, text, box, "text_layer"))
    # Merge fragments on the same visual line (PDF generators often split lines into pieces).
    segs.sort(key=lambda s: (round(s.box.y * 400), s.box.x))
    merged: list[SegmentDraft] = []
    for s in segs:
        if merged:
            m = merged[-1]
            same_line = abs((m.box.y + m.box.h / 2) - (s.box.y + s.box.h / 2)) < 0.4 * min(m.box.h, s.box.h)
            close = 0 <= s.box.x - (m.box.x + m.box.w) < 0.05
            if same_line and close:
                x0, y0 = min(m.box.x, s.box.x), min(m.box.y, s.box.y)
                x1, y1 = max(m.box.x1, s.box.x1), max(m.box.y1, s.box.y1)
                merged[-1] = SegmentDraft(page_index, m.kind if m.kind == s.kind else "text", m.text + " " + s.text,
                                          NormBox(x0, y0, x1 - x0, y1 - y0), "text_layer")
                continue
        merged.append(s)
    return merged


_EQ_RE = re.compile(r"[=∑∫√±≤≥≠^]|\b(sin|cos|log|lim|dx|dy)\b")


def _looks_like_equation(text: str) -> bool:
    letters = sum(c.isalpha() for c in text)
    return bool(_EQ_RE.search(text)) and letters < 0.6 * max(len(text), 1)


def _figure_segments(page: fitz.Page, page_index: int) -> list[SegmentDraft]:
    """Diagrams (vector drawings) and embedded pictures on text-layer pages."""
    W, H = page.rect.width, page.rect.height  # displayed
    rects: list[fitz.Rect] = []
    try:
        for d in page.get_drawings():
            r = fitz.Rect(d["rect"])
            if r.width < 3 and r.height < 3:
                continue
            rects.append(r)
    except Exception:  # pragma: no cover - malformed drawings
        pass
    for info in page.get_image_info():
        r = fitz.Rect(info["bbox"])
        unrot_area = page.mediabox.width * page.mediabox.height
        if r.width * r.height > 0.85 * unrot_area:
            continue  # full-page scan image behind a text layer
        rects.append(r)
    # cluster overlapping / nearby rectangles
    clusters: list[fitz.Rect] = []
    for r in rects:
        grown = fitz.Rect(r.x0 - 6, r.y0 - 6, r.x1 + 6, r.y1 + 6)
        merged = False
        for i, c in enumerate(clusters):
            if c.intersects(grown):
                clusters[i] = c | r
                merged = True
                break
        if not merged:
            clusters.append(fitz.Rect(r))
    changed = True
    while changed:
        changed = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if clusters[i].intersects(clusters[j]):
                    clusters[i] = clusters[i] | clusters[j]
                    clusters.pop(j)
                    changed = True
                    break
            if changed:
                break
    out = []
    for c in clusters:
        box = unrotated_rect_to_norm(page, c)
        if box.w * W < 40 or box.h * H < 30:
            continue  # underlines, rules, small marks
        if box.w > 0.95 and box.h > 0.95:
            continue
        out.append(SegmentDraft(page_index, "figure", "", box, "text_layer"))
    return out


# ---------------------------------------------------------------- image-only pages


def _marked_image(img: Image.Image, regions: list[Region]) -> Image.Image:
    marked = img.convert("RGB").copy()
    draw = ImageDraw.Draw(marked)
    size = max(12, img.height // 80)
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - very old Pillow
        font = ImageFont.load_default()
    colors = [(220, 30, 30), (30, 90, 220)]
    for i, r in enumerate(regions, start=1):
        col = colors[i % 2]
        draw.rectangle([r.x0 - 2, r.y0 - 2, r.x1 + 2, r.y1 + 2], outline=col, width=2)
        label = str(i)
        tx = max(0, r.x0 - size * len(label) // 1.6 - 6)
        draw.rectangle([tx - 1, r.y0 - 2, tx + size * 0.62 * len(label) + 3, r.y0 + size + 1], fill=(255, 255, 255))
        draw.text((tx + 1, r.y0 - 1), label, fill=col, font=font)
    return marked


def _ocr_with_model(provider: ModelProvider, page_number: int, img: Image.Image,
                    regions: list[Region]) -> harness.schemas.OcrOut:
    req = harness.build_ocr_request(page_number, png_bytes(img), png_bytes(_marked_image(img, regions)), len(regions))
    last: Exception | None = None
    for _ in range(settings.model_repair_attempts + 1):
        resp = provider.generate(req)
        try:
            return harness.parse_ocr(resp.data, len(regions))
        except (ModelOutputError, ValueError) as e:  # pydantic ValidationError is a ValueError
            last = e
    raise ModelOutputError(f"OCR output invalid: {last}")


def _ocr_with_tesseract(img: Image.Image, page_index: int) -> list[SegmentDraft]:
    exe = shutil.which("tesseract")
    if not exe:
        raise PermanentModelError("Tesseract is not installed.")
    with tempfile.TemporaryDirectory() as td:
        path = f"{td}/page.png"
        img.save(path)
        res = subprocess.run([exe, path, "stdout", "tsv"], capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        raise PermanentModelError("Tesseract failed on this page.")
    lines: dict[tuple, list] = {}
    for row in res.stdout.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or not cols[11].strip():
            continue
        key = (cols[2], cols[3], cols[4])
        lines.setdefault(key, []).append(cols)
    segs = []
    for words in lines.values():
        x0 = min(int(w[6]) for w in words)
        y0 = min(int(w[7]) for w in words)
        x1 = max(int(w[6]) + int(w[8]) for w in words)
        y1 = max(int(w[7]) + int(w[9]) for w in words)
        conf = [float(w[10]) for w in words if w[10] not in ("-1", "")]
        text = " ".join(w[11] for w in words)
        segs.append(SegmentDraft(page_index, "text", text, pixel_box_to_norm(x0, y0, x1, y1, img.width, img.height),
                                 "ocr_tesseract", legible=(sum(conf) / len(conf) if conf else 0) >= 55))
    segs.sort(key=lambda s: (s.box.y, s.box.x))
    return segs


def _vision_image(page: fitz.Page) -> Image.Image:
    """Render at a size a vision model will not resize, so region boxes stay exact."""
    img = render_page(page, dpi=200)
    tw, th = resized_size(img.width, img.height)
    if (tw, th) != img.size:
        img = img.resize((tw, th), Image.Resampling.LANCZOS)
    return img


# PyMuPDF is not thread-safe, and image pages are read in parallel: hold this for every use of a page.
_pdf_lock = threading.Lock()


def _process_image_page(page: fitz.Page, draft: PageDraft, provider: ModelProvider, flags: list[Flag]) -> None:
    pno = draft.index + 1
    with _pdf_lock:
        img = _vision_image(page)
    analysis = analyse_page_image(img, segment=True)
    draft.is_blank = analysis.is_blank
    draft.skew = analysis.skew_degrees
    draft.quality.update(ink_ratio=analysis.ink_ratio, contrast=analysis.contrast, sharpness=analysis.sharpness,
                         skew_degrees=analysis.skew_degrees, regions=len(analysis.regions))
    for issue in analysis.issues:
        flags.append(Flag(issue, "warning", {"low_contrast": "Scan has low contrast.",
                                             "blurry": "Scan appears blurry."}[issue], pno))
    if analysis.is_blank:
        return
    if abs(analysis.skew_degrees) >= 1.0:
        flags.append(Flag("skewed", "info", f"Page is skewed by about {analysis.skew_degrees:g}°; regions were "
                                            "detected on a deskewed copy.", pno))
    engine = settings.ocr_engine.lower()
    if engine == "tesseract":
        try:
            draft.segments = _ocr_with_tesseract(img, draft.index)
            draft.text_source = "ocr_tesseract"
        except PermanentModelError as e:
            flags.append(Flag("ocr_unavailable", "blocking", f"{e} Page {pno} has no text layer.", pno))
        return
    if engine != "model" or not provider.supports_vision:
        flags.append(Flag("ocr_unavailable", "blocking",
                          f"Page {pno} is a scan without a text layer and no OCR engine is configured "
                          "(demo mode cannot read handwriting). Configure a vision model or grade manually.", pno))
        draft.segments = [SegmentDraft(draft.index, r.kind_hint, "", pixel_box_to_norm(
            r.x0, r.y0, r.x1, r.y1, img.width, img.height), "layout_only", legible=False) for r in analysis.regions]
        return

    regions = analysis.regions
    if analysis.sideways_suspected or not regions:
        # Let the model tell us the orientation using a coarse single region over the page.
        regions = regions or [Region(0, 0, img.width, img.height, "text")]
    ocr = _ocr_with_model(provider, pno, img, regions)
    correction = OCR_ORIENTATION_TO_CORRECTION[ocr.orientation]
    if correction:
        draft.correction = correction
        with _pdf_lock:
            apply_rotation_correction(page, correction)
            draft.width, draft.height = page.rect.width, page.rect.height
            img = _vision_image(page)
        flags.append(Flag("rotated", "info", f"Page {pno} was rotated {correction}° for reading "
                                             "(the original file is unchanged).", pno))
        analysis = analyse_page_image(img, segment=True)
        regions = analysis.regions
        if not regions:
            return
        ocr = _ocr_with_model(provider, pno, img, regions)
    elif analysis.sideways_suspected:
        flags.append(Flag("rotation_uncertain", "warning",
                          f"Page {pno} looked rotated, but the reader reported it upright; please check it.", pno))
        regions = segment_lines(binarize(to_gray(img)))
        if not regions:
            return
        ocr = _ocr_with_model(provider, pno, img, regions)
    by_num = {r.region_number: r for r in ocr.regions}
    illegible = unreadable = 0
    for i, reg in enumerate(regions, start=1):
        o = by_num[i]
        if o.kind == "blank":
            continue
        legible = o.legible != "no"
        illegible += 0 if o.legible == "yes" else 1
        unreadable += 1 if o.legible == "no" and o.kind != "figure" else 0
        kind = {"crossed_out": "crossed_out"}.get(o.kind, o.kind)
        draft.segments.append(SegmentDraft(draft.index, kind, o.transcription.strip(),
                                           pixel_box_to_norm(reg.x0, reg.y0, reg.x1, reg.y1, img.width, img.height),
                                           "ocr_model", legible=legible))
    draft.text_source = "ocr_model"
    draft.quality["illegible_regions"] = illegible
    # Handwriting that is only partly clear is normal and is handled per answer ("parts of this answer could
    # not be read"); the page is flagged only when writing on it could not be read at all.
    if unreadable:
        flags.append(Flag("poor_legibility", "warning",
                          f"Some writing on page {pno} could not be read. Check the marks for answers on this page.",
                          pno))
    if ocr.page_notes.strip():
        draft.quality["reader_notes"] = ocr.page_notes.strip()[:500]


def split_at_question_labels(segments: list[SegmentDraft]) -> list[SegmentDraft]:
    """Split a text block where a new answer starts inside it ("…the end of 5(b).\\n4. a) Cost, …").

    A reader sometimes returns several answers as one block; answers are mapped block by block, so a block
    holding the end of one answer and the start of the next would be given wholly to one of them. Splits happen
    only at lines that start with a part label ("4. a)", "b)"), a prefixed label ("Q4", "Ans 4") or a number
    standing alone on its line; numbered points inside an answer ("3) Temporal …") are left alone. The pieces
    keep the block's box: where the label sits inside it is not known, so no narrower location is claimed."""
    from .identify import detect_label  # identify imports this module

    out: list[SegmentDraft] = []
    for s in segments:
        lines = (s.text or "").split("\n")
        if s.kind != "text" or len(lines) < 2:
            out.append(s)
            continue
        cuts = [0]
        for i, line in enumerate(lines[1:], start=1):
            lb = detect_label(line, s.box)
            if lb and (lb.strong or lb.sub or re.fullmatch(r"\s*\d{1,2}\s*[\.\):]?\s*", line)):
                if "\n".join(lines[cuts[-1]:i]).strip():
                    cuts.append(i)
        if len(cuts) == 1:
            out.append(s)
            continue
        for a, b in zip(cuts, cuts[1:] + [len(lines)]):
            piece = "\n".join(lines[a:b]).strip()
            if piece:
                out.append(SegmentDraft(s.page_index, s.kind, piece, s.box, s.source, legible=s.legible))
    return out


# ---------------------------------------------------------------- orchestration


def analyse_document(data: bytes, provider: ModelProvider) -> tuple[list[PageDraft], list[Flag], dict[str, Any]]:
    doc = open_and_validate(data)
    flags: list[Flag] = []
    drafts: list[PageDraft] = []
    page_flags: list[list[Flag]] = []  # per page, so the order never depends on which page is read first
    pages: list[fitz.Page] = []
    scans: list[int] = []  # indexes of pages without a text layer
    try:
        for idx in range(doc.page_count):
            page = doc[idx]
            pages.append(page)
            found: list[Flag] = []
            draft = PageDraft(index=idx, width=page.rect.width, height=page.rect.height, pdf_rotation=page.rotation)
            words = page.get_text("words")
            chars = sum(len(w[4]) for w in words)
            pno = idx + 1
            # Effective resolution of a full-page scan image, if any.
            for info in page.get_image_info():
                r = fitz.Rect(info["bbox"])
                if r.width * r.height > 0.5 * page.mediabox.width * page.mediabox.height and r.width > 0:
                    dpi = info["width"] / (r.width / 72.0)
                    if r.width > 9 * 72 and r.height > 12 * 72:
                        # Placed larger than any exam sheet (phone-photo PDFs often use the photo's pixel size as
                        # the page size), so the page box says nothing about the paper. Assume an A4 sheet across
                        # the photo's short side.
                        dpi = min(info["width"], info["height"]) / 8.27
                    draft.quality["scan_dpi"] = round(dpi)
                    if dpi < 120:
                        found.append(Flag("low_resolution", "warning",
                                          f"Page {pno} was scanned at about {round(dpi)} dpi; 200+ is recommended.", pno))
                    break
            if chars >= 15:
                corr = _text_direction_correction(page)
                if corr:
                    draft.correction = corr
                    apply_rotation_correction(page, corr)
                    draft.width, draft.height = page.rect.width, page.rect.height
                    found.append(Flag("rotated", "info", f"Page {pno} was rotated {corr}° for reading "
                                                         "(the original file is unchanged).", pno))
                draft.text_source = "text_layer"
                draft.segments = _text_layer_segments(page, idx) + _figure_segments(page, idx)
                draft.quality["chars"] = chars
            else:
                scans.append(idx)
            drafts.append(draft)
            page_flags.append(found)

        def read_scan(i: int) -> None:
            _process_image_page(pages[i], drafts[i], provider, page_flags[i])

        for _ in map_in_order(provider, read_scan, scans):
            pass
        for draft, found in zip(drafts, page_flags):
            flags += found
            if draft.is_blank:
                flags.append(Flag("blank_page", "info", f"Page {draft.index + 1} is blank.", draft.index + 1))
    finally:
        doc.close()

    # Identity information (name, roll number…) is excluded from everything sent to a model.
    for d in drafts:
        for s in d.segments:
            if s.text and len(s.text) < 90 and IDENTITY_RE.search(s.text) and s.box.y < 0.3:
                s.kind = "header"

    for d in drafts:
        d.segments = split_at_question_labels(d.segments)

    content_segments = [s for d in drafts for s in d.segments if s.kind != "header" and (s.text or s.kind == "figure")]
    if not content_segments and not any(f.severity == "blocking" for f in flags):
        if all(d.is_blank for d in drafts):
            flags.append(Flag("all_blank", "blocking", "Every page of this script is blank."))
        else:
            flags.append(Flag("no_content", "blocking", "No readable content was found in this script."))
    report = {
        "page_count": len(drafts),
        "text_layer_pages": sum(1 for d in drafts if d.text_source == "text_layer"),
        "ocr_pages": sum(1 for d in drafts if d.text_source.startswith("ocr")),
        "blank_pages": sum(1 for d in drafts if d.is_blank),
        "rotated_pages": sum(1 for d in drafts if d.correction),
        "segments": sum(len(d.segments) for d in drafts),
        "ocr_engine": settings.ocr_engine if any(d.text_source.startswith("ocr") for d in drafts) else None,
    }
    return drafts, flags, report


def preprocess_submission(db: Session, sub: Submission, provider: ModelProvider) -> list[Flag]:
    """Run Stage A for one script and persist pages and segments (idempotent)."""
    data = read_bytes(sub.file)
    try:
        drafts, flags, report = analyse_document(data, provider)
    except DocumentRejected as e:
        drafts, flags, report = [], [e.flag], {"page_count": 0}

    db.execute(delete(QuestionAssignment).where(QuestionAssignment.submission_id == sub.id))
    db.execute(delete(Segment).where(Segment.submission_id == sub.id))
    db.execute(delete(Page).where(Page.submission_id == sub.id))
    db.flush()
    for d in drafts:
        db.add(Page(submission_id=sub.id, index=d.index, width=d.width, height=d.height, pdf_rotation=d.pdf_rotation,
                    rotation_correction=d.correction, skew_degrees=d.skew, text_source=d.text_source,
                    is_blank=d.is_blank, quality=d.quality))
        for order, s in enumerate(d.segments):
            db.add(Segment(submission_id=sub.id, key=f"p{d.index + 1}-s{order + 1}", page_index=d.index,
                           order_index=order, kind=s.kind, text=s.text, x=s.box.x, y=s.box.y, w=s.box.w, h=s.box.h,
                           source=s.source, legible=s.legible))
    sub.page_count = report.get("page_count", 0)
    sub.document_report = report
    keep = [f for f in (sub.flags or []) if f.get("code", "").startswith("upload_")]
    sub.flags = keep + [f.as_dict() for f in flags]
    db.flush()
    return flags
