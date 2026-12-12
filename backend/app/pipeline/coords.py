"""Coordinate convention — the single source of truth.

Stored boxes are ``NormBox(x, y, w, h)`` in ``[0, 1]`` relative to the **displayed page**
(the page as a reader sees it, after the PDF's own ``/Rotate`` and any rotation correction
found during preprocessing), origin top-left, y downwards.

PyMuPDF facts this module relies on (verified in tests/test_coords.py):
* ``page.get_text`` returns coordinates in *unrotated* page space.
* ``rect * page.rotation_matrix`` maps unrotated space to displayed space; ``page.rect`` is the
  displayed rectangle; drawing and annotation methods take unrotated coordinates, so displayed
  rectangles are mapped back with ``page.derotation_matrix``.
* ``page.get_pixmap`` renders the displayed page, so pixel boxes divide by the pixmap size.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import pymupdf as fitz


@dataclass(frozen=True)
class NormBox:
    x: float
    y: float
    w: float
    h: float

    def clamp(self) -> "NormBox":
        x0 = min(max(self.x, 0.0), 1.0)
        y0 = min(max(self.y, 0.0), 1.0)
        x1 = min(max(self.x + self.w, 0.0), 1.0)
        y1 = min(max(self.y + self.h, 0.0), 1.0)
        return NormBox(x0, y0, max(x1 - x0, 0.0), max(y1 - y0, 0.0))

    @property
    def x1(self) -> float:
        return self.x + self.w

    @property
    def y1(self) -> float:
        return self.y + self.h

    def is_valid(self) -> bool:
        return (0 <= self.x <= 1 and 0 <= self.y <= 1 and self.w > 0 and self.h > 0
                and self.x + self.w <= 1.0001 and self.y + self.h <= 1.0001)


def union(boxes: Iterable[NormBox]) -> NormBox:
    boxes = list(boxes)
    if not boxes:
        raise ValueError("union of no boxes")
    x0 = min(b.x for b in boxes)
    y0 = min(b.y for b in boxes)
    x1 = max(b.x1 for b in boxes)
    y1 = max(b.y1 for b in boxes)
    return NormBox(x0, y0, x1 - x0, y1 - y0)


def apply_rotation_correction(page: fitz.Page, correction: int) -> None:
    """Rotate a page *of a working copy* so its displayed frame is upright."""
    if correction % 360:
        page.set_rotation((page.rotation + correction) % 360)


def unrotated_rect_to_norm(page: fitz.Page, rect: fitz.Rect | tuple) -> NormBox:
    r = fitz.Rect(rect) * page.rotation_matrix
    r.normalize()
    W, H = page.rect.width, page.rect.height
    return NormBox(r.x0 / W, r.y0 / H, r.width / W, r.height / H).clamp()


def norm_to_unrotated_rect(page: fitz.Page, box: NormBox) -> fitz.Rect:
    W, H = page.rect.width, page.rect.height
    disp = fitz.Rect(box.x * W, box.y * H, box.x1 * W, box.y1 * H)
    r = disp * page.derotation_matrix
    r.normalize()
    return r


def norm_to_display_rect(page: fitz.Page, box: NormBox) -> fitz.Rect:
    W, H = page.rect.width, page.rect.height
    return fitz.Rect(box.x * W, box.y * H, box.x1 * W, box.y1 * H)


def pixel_box_to_norm(x0: float, y0: float, x1: float, y1: float, img_w: int, img_h: int) -> NormBox:
    return NormBox(x0 / img_w, y0 / img_h, (x1 - x0) / img_w, (y1 - y0) / img_h).clamp()


def norm_to_pixel_box(box: NormBox, img_w: int, img_h: int) -> tuple[int, int, int, int]:
    return (round(box.x * img_w), round(box.y * img_h), round(box.x1 * img_w), round(box.y1 * img_h))


def pad(box: NormBox, px: float, py: float | None = None) -> NormBox:
    py = px if py is None else py
    return NormBox(box.x - px, box.y - py, box.w + 2 * px, box.h + 2 * py).clamp()


def open_working_copy(pdf_bytes: bytes, corrections: dict[int, int] | None = None) -> fitz.Document:
    """Open an in-memory copy with rotation corrections applied (the original bytes are untouched)."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    for idx, corr in (corrections or {}).items():
        if 0 <= idx < doc.page_count:
            apply_rotation_correction(doc[idx], corr)
    return doc
