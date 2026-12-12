"""Page rendering helpers (displayed frame, rotation corrections applied)."""
from __future__ import annotations

import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from ..config import settings
from .coords import NormBox, apply_rotation_correction, norm_to_pixel_box


def render_page(page: fitz.Page, dpi: int, gray: bool = False) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY if gray else fitz.csRGB, alpha=False)
    mode = "L" if gray else "RGB"
    return Image.frombytes(mode, (pix.width, pix.height), pix.samples)


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_page_png_cached(pdf_bytes: bytes, cache_key: str, page_index: int, correction: int,
                           dpi: int = 110) -> bytes:
    """Render one page for the viewer. Cached on disk under the private data directory."""
    cache_dir: Path = settings.data_dir / "cache" / "renders"
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{cache_key}_{page_index}_{correction}_{dpi}.png"
    if path.exists():
        return path.read_bytes()
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        page = doc[page_index]
        apply_rotation_correction(page, correction)
        data = png_bytes(render_page(page, dpi))
    finally:
        doc.close()
    path.write_bytes(data)
    return data


def crop_region_png(page: fitz.Page, box: NormBox, dpi: int = 150, max_side: int = 1400) -> bytes:
    img = render_page(page, dpi)
    x0, y0, x1, y1 = norm_to_pixel_box(box, img.width, img.height)
    pad = 8
    crop = img.crop((max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad)))
    if max(crop.size) > max_side:
        scale = max_side / max(crop.size)
        crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.Resampling.LANCZOS)
    return png_bytes(crop)
