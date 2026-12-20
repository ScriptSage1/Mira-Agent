"""Deterministic analysis of page images (scans): quality, skew, orientation, line regions.

Everything here is classical image processing on numpy arrays, so the regions (and therefore
every evidence box derived from them) come from the actual ink on the page, never from a model.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from PIL import Image


@dataclass
class Region:
    """A pixel box on the analysed (displayed-frame) image."""

    x0: int
    y0: int
    x1: int
    y1: int
    kind_hint: str = "text"  # text | figure

    @property
    def h(self) -> int:
        return self.y1 - self.y0

    @property
    def w(self) -> int:
        return self.x1 - self.x0


@dataclass
class ImageAnalysis:
    width: int
    height: int
    ink_ratio: float
    contrast: float
    sharpness: float
    is_blank: bool
    skew_degrees: float
    sideways_suspected: bool
    regions: list[Region] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def to_gray(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"), dtype=np.uint8)


def otsu_threshold(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = gray.size
    sum_total = np.dot(np.arange(256), hist)
    w_b = 0.0
    sum_b = 0.0
    best, best_t = -1.0, 128
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_total - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, best_t = between, t
    return best_t


def ink_paper_levels(gray: np.ndarray) -> tuple[float, float]:
    """(ink level, paper level): darkest 0.3 % and the median, robust to sparse pages."""
    return float(np.percentile(gray, 0.3)), float(np.percentile(gray, 60))


def stretch(gray: np.ndarray) -> np.ndarray | None:
    """Map ink..paper to 0..255 so faint scans binarise like clean ones. None if the page is uniform."""
    lo, hi = ink_paper_levels(gray)
    if hi - lo < 6:
        return None
    out = (gray.astype(np.float32) - lo) * (255.0 / (hi - lo))
    return np.clip(out, 0, 255).astype(np.uint8)


def binarize(gray: np.ndarray) -> np.ndarray:
    s = stretch(gray)
    if s is None:
        return np.zeros_like(gray, dtype=bool)
    t = otsu_threshold(s)
    return s < min(t, 170)


def _laplacian_variance(gray: np.ndarray) -> float:
    g = gray.astype(np.float32)
    lap = (-4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:])
    return float(lap.var())


def _projection_score(binary: np.ndarray) -> float:
    rows = binary.sum(axis=1).astype(np.float64)
    if rows.sum() == 0:
        return 0.0
    return float(np.var(rows) / (rows.mean() + 1e-6))


def estimate_skew(binary: np.ndarray, max_angle: float = 8.0, step: float = 0.5) -> float:
    """Angle (degrees, counter-clockwise positive) that best aligns text rows horizontally."""
    h, w = binary.shape
    scale = 600 / max(h, w) if max(h, w) > 600 else 1.0
    img = Image.fromarray((binary * 255).astype(np.uint8))
    if scale < 1:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.BILINEAR)
    best_angle, best_score = 0.0, -1.0
    angle = -max_angle
    while angle <= max_angle + 1e-9:
        rot = np.asarray(img.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=0)) > 64
        score = _projection_score(rot)
        if score > best_score:
            best_score, best_angle = score, angle
        angle += step
    return round(best_angle, 2)


def sideways_score(binary: np.ndarray) -> tuple[float, float]:
    """(row-projection score, column-projection score). Text lines make the row score dominate."""
    return _projection_score(binary), _projection_score(binary.T)


def _group_runs(mask: np.ndarray, max_gap: int) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return runs
    start = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > max_gap + 1:
            runs.append((start, prev + 1))
            start = i
        prev = i
    runs.append((start, prev + 1))
    return runs


def segment_lines(binary: np.ndarray) -> list[Region]:
    """Split a binarised page into line regions (and tall figure regions)."""
    h, w = binary.shape
    work = binary.copy()
    # Remove ruled lines / long horizontal strokes (lined paper, underlines spanning the page).
    row_counts = work.sum(axis=1)
    ruled = row_counts > 0.6 * w
    work[ruled, :] = False
    # Ignore a thin border margin where scanner shadows live.
    m = max(2, int(0.012 * min(h, w)))
    work[:m, :] = False
    work[-m:, :] = False
    work[:, :m] = False
    work[:, -m:] = False

    # A notebook margin can join every written line into one page-sized
    # region. Ignore persistent narrow vertical strokes near either edge
    # for segmentation only. The image and central diagrams stay intact.
    x = np.arange(w)
    side = (x < 0.23 * w) | (x > 0.77 * w)
    persistent = side & (work.sum(axis=0) > 0.45 * h)
    for left, right in _group_runs(persistent, max_gap=0):
        if right - left <= max(4, w // 80):
            work[:, left:right] = False

    min_row_ink = max(2, int(0.002 * w))
    rows = work.sum(axis=1) >= min_row_ink
    bands = _group_runs(rows, max_gap=max(1, h // 400))
    bands = [(a, b) for a, b in bands if b - a >= max(3, h // 500)]
    if not bands:
        return []
    heights = sorted(b - a for a, b in bands)
    median_h = heights[len(heights) // 2]

    regions: list[Region] = []
    big_gap = max(int(0.12 * w), 8)
    for a, b in bands:
        cols = work[a:b].sum(axis=0) >= 1
        for c0, c1 in _group_runs(cols, max_gap=big_gap):
            if c1 - c0 < max(4, w // 200):
                continue
            ink = work[a:b, c0:c1].sum()
            if ink < max(12, 0.01 * (b - a) * (c1 - c0) * 0.1):
                continue
            kind = "figure" if (b - a) > 3.2 * median_h and (c1 - c0) > 0.15 * w else "text"
            regions.append(Region(c0, a, c1, b, kind))

    # Very tall "text" bands are usually several touching lines; split by local minima.
    out: list[Region] = []
    for r in regions:
        if r.kind_hint == "text" and r.h > 2.2 * median_h and median_h > 0:
            prof = work[r.y0:r.y1, r.x0:r.x1].sum(axis=1)
            n = max(2, round(r.h / median_h))
            cuts = [r.y0]
            for k in range(1, n):
                target = int(k * r.h / n)
                lo, hi = max(1, target - median_h // 3), min(r.h - 1, target + median_h // 3)
                if hi > lo:
                    cuts.append(r.y0 + lo + int(np.argmin(prof[lo:hi])))
            cuts.append(r.y1)
            for y0, y1 in zip(cuts, cuts[1:]):
                if y1 - y0 >= 3:
                    out.append(Region(r.x0, y0, r.x1, y1, "text"))
        else:
            out.append(r)
    # Tighten boxes to the ink they contain.
    tight: list[Region] = []
    for r in out:
        sub = work[r.y0:r.y1, r.x0:r.x1]
        ys = np.flatnonzero(sub.any(axis=1))
        xs = np.flatnonzero(sub.any(axis=0))
        if ys.size == 0 or xs.size == 0:
            continue
        tight.append(Region(r.x0 + int(xs[0]), r.y0 + int(ys[0]), r.x0 + int(xs[-1]) + 1,
                            r.y0 + int(ys[-1]) + 1, r.kind_hint))
    tight.sort(key=lambda r: (r.y0, r.x0))
    return tight


def rotate_regions_back(regions: list[Region], angle: float, w: int, h: int) -> list[Region]:
    """Map boxes found on an image rotated by ``angle`` (PIL, about the centre) back to the original."""
    if abs(angle) < 1e-6:
        return regions
    theta = math.radians(angle)  # PIL rotates counter-clockwise; undo with the inverse
    cx, cy = w / 2, h / 2
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    out: list[Region] = []
    for r in regions:
        pts = [(r.x0, r.y0), (r.x1, r.y0), (r.x0, r.y1), (r.x1, r.y1)]
        mapped = []
        for x, y in pts:
            dx, dy = x - cx, y - cy
            # inverse of a CCW rotation in image coordinates (y down)
            ox = cx + dx * cos_t - dy * sin_t
            oy = cy + dx * sin_t + dy * cos_t
            mapped.append((ox, oy))
        xs = [p[0] for p in mapped]
        ys = [p[1] for p in mapped]
        out.append(Region(max(0, int(min(xs))), max(0, int(min(ys))), min(w, int(math.ceil(max(xs)))),
                          min(h, int(math.ceil(max(ys)))), r.kind_hint))
    return out


def analyse_page_image(img: Image.Image, *, segment: bool = True) -> ImageAnalysis:
    gray = to_gray(img)
    h, w = gray.shape
    binary = binarize(gray)
    ink_ratio = float(binary.mean())
    ink, paper = ink_paper_levels(gray)
    contrast = paper - ink
    stretched = stretch(gray)
    sharp = _laplacian_variance(stretched if stretched is not None else gray)
    is_blank = ink_ratio < 0.0015 or contrast < 6
    issues: list[str] = []
    skew = 0.0
    sideways = False
    regions: list[Region] = []
    if not is_blank:
        row_s, col_s = sideways_score(binary)
        sideways = col_s > 1.6 * row_s and col_s > 2.0
        skew = 0.0 if sideways else estimate_skew(binary)
        if contrast < 70:
            issues.append("low_contrast")
        if sharp < 40:
            issues.append("blurry")
        if segment and not sideways:
            if abs(skew) >= 0.75:
                pil_bin = Image.fromarray((binary * 255).astype(np.uint8))
                rot = np.asarray(pil_bin.rotate(skew, resample=Image.Resampling.NEAREST, fillcolor=0)) > 127
                regions = rotate_regions_back(segment_lines(rot), skew, w, h)
            else:
                regions = segment_lines(binary)
    return ImageAnalysis(width=w, height=h, ink_ratio=round(ink_ratio, 5), contrast=round(contrast, 2),
                         sharpness=round(sharp, 1), is_blank=is_blank, skew_degrees=skew,
                         sideways_suspected=sideways, regions=regions, issues=issues)


def resized_size(width: int, height: int, max_edge: int = 2576, max_tokens: int = 4784) -> tuple[int, int]:
    """Size a vision model processes an image at (so we can send it pre-resized and keep
    coordinates exact). Mirrors the documented resize rule for current Claude models."""
    def fits(w: int, h: int) -> bool:
        return (math.ceil(w / 28) * 28 <= max_edge and math.ceil(h / 28) * 28 <= max_edge
                and math.ceil(w / 28) * math.ceil(h / 28) <= max_tokens)

    if fits(width, height):
        return width, height
    if height > width:
        hh, ww = resized_size(height, width, max_edge, max_tokens)
        return ww, hh
    aspect = width / height
    lo, hi = 1, width
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits(mid, max(round(mid / aspect), 1)):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo / aspect), 1)
