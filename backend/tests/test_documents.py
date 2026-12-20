"""Document preprocessing, layout analysis, coordinates and question identification."""
from __future__ import annotations

import pymupdf as fitz
import pytest

from app.demo import sample_docs as sd
from app.pipeline import preprocess as pp
from app.pipeline.coords import NormBox, norm_to_unrotated_rect, unrotated_rect_to_norm
from app.pipeline.identify import detect_label, normalize_qnum
from app.pipeline.layout import analyse_page_image, resized_size
from tests.conftest import ScriptedProvider
from app.ai.providers.mock_provider import MockProvider


def iou(a, b) -> float:
    ax0, ay0, aw, ah = a
    bx0, by0, bw, bh = b
    ix = max(0.0, min(ax0 + aw, bx0 + bw) - max(ax0, bx0))
    iy = max(0.0, min(ay0 + ah, by0 + bh) - max(ay0, by0))
    inter = ix * iy
    return inter / (aw * ah + bw * bh - inter) if inter else 0.0


# ---------------------------------------------------------------- coordinates


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_coordinate_roundtrip_all_rotations(rotation):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((50, 100), "Lexical", fontsize=20)
    page.set_rotation(rotation)
    word = fitz.Rect(page.get_text("words")[0][:4])
    norm = unrotated_rect_to_norm(page, word)
    assert norm.is_valid()
    back = norm_to_unrotated_rect(page, norm)
    assert all(abs(a - b) < 0.01 for a, b in zip(back, word))
    # The normalised box must point at the text in a rendering of the displayed page.
    pix = page.get_pixmap(dpi=72)
    import numpy as np

    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    ys, xs = np.nonzero(arr[:, :, 0] < 128)
    ink = (xs.min() / pix.width, ys.min() / pix.height, xs.max() / pix.width, ys.max() / pix.height)
    assert norm.x - 0.01 <= ink[0] and ink[2] <= norm.x1 + 0.01
    assert norm.y - 0.01 <= ink[1] and ink[3] <= norm.y1 + 0.01


def test_resized_size_matches_documented_examples():
    assert resized_size(1920, 1080, 1568, 1568) == (1456, 819)
    assert resized_size(1075, 1520, 1568, 1568) == (924, 1307)


# ---------------------------------------------------------------- validation


def test_corrupted_pdf_is_rejected():
    with pytest.raises(pp.DocumentRejected) as e:
        pp.open_and_validate(sd.corrupted_pdf())
    assert e.value.flag.severity == "blocking"
    with pytest.raises(pp.DocumentRejected):
        pp.open_and_validate(b"not a pdf at all")


def test_password_protected_pdf_is_rejected():
    import pymupdf as fitz

    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Q1. answer")
    data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret-pw", owner_pw="owner-pw")
    with pytest.raises(pp.DocumentRejected) as e:
        pp.open_and_validate(data)
    assert e.value.flag.code == "encrypted_pdf"


def test_blank_document_is_blocked():
    drafts, flags, _ = pp.analyse_document(sd.blank_pdf(2), MockProvider())
    codes = {f.code for f in flags}
    assert "blank_page" in codes and "all_blank" in codes
    assert any(f.severity == "blocking" for f in flags)


# ---------------------------------------------------------------- digital scripts


def test_clean_digital_script_segments_and_identity_header():
    pdf = sd.typed_script("22CS001", "Aarav Mehta", sd.STRONG, ["1", "2a", "2b", "3", "4"])
    drafts, flags, report = pp.analyse_document(pdf, MockProvider())
    assert report["text_layer_pages"] == report["page_count"]
    segs = [s for d in drafts for s in d.segments]
    headers = [s for s in segs if s.kind == "header"]
    assert headers and all("Name" in s.text or "Roll" in s.text for s in headers)
    assert any("LIFO" in s.text for s in segs)
    assert any(s.kind == "figure" for s in segs), "the drawn BST must become a figure segment"
    assert all(s.box.is_valid() for s in segs)
    assert not any(f.severity == "blocking" for f in flags)


def test_equation_lines_are_detected():
    pdf = sd.typed_script("X", "Y", {"2b": ["(b) T(n) = T(n/2) + c", "k = log2 n"]}, ["2b"])
    drafts, _, _ = pp.analyse_document(pdf, MockProvider())
    kinds = {s.text: s.kind for d in drafts for s in d.segments}
    assert kinds["(b) T(n) = T(n/2) + c"] == "equation"


def test_rotated_page_is_corrected_without_modifying_original():
    pdf = sd.typed_script("22CS005", "E", sd.STRONG, ["1", "2a", "2b", "3", "4"], split_after="2a", rotate_page=1)
    drafts, flags, _ = pp.analyse_document(pdf, MockProvider())
    assert drafts[1].correction == 270
    assert any(f.code == "rotated" for f in flags)
    # boxes on the corrected page are upright: lines are wider than tall
    assert all(s.box.w > s.box.h for s in drafts[1].segments if s.kind == "text")
    assert fitz.open(stream=pdf)[1].rotation == 90  # original untouched


# ---------------------------------------------------------------- scanned scripts


@pytest.mark.parametrize("kwargs", [dict(), dict(skew=1.5), dict(dpi=96, poor=True)])
def test_scan_line_regions_match_ground_truth(kwargs):
    pdf, truth = sd.scanned_script("22CS007", "G", sd.STRONG, ["1", "2a"], seed=3, **kwargs)
    doc = fitz.open(stream=pdf)
    img = pp._vision_image(doc[0])
    analysis = analyse_page_image(img)
    regions = [(r.x0 / img.width, r.y0 / img.height, r.w / img.width, r.h / img.height) for r in analysis.regions]
    matched = sum(1 for box, _ in truth[0] if max((iou(box, r) for r in regions), default=0) >= 0.5)
    assert matched >= 0.9 * len(truth[0]), (matched, len(truth[0]), len(regions))
    if kwargs.get("skew"):
        assert abs(analysis.skew_degrees + kwargs["skew"]) <= 0.5
    if kwargs.get("poor"):
        assert "low_contrast" in analysis.issues


def test_scan_without_ocr_is_flagged_not_silently_processed():
    pdf, _ = sd.scanned_script("22CS007", "G", sd.STRONG, ["1"], seed=1)
    drafts, flags, _ = pp.analyse_document(pdf, MockProvider())
    assert any(f.code == "ocr_unavailable" and f.severity == "blocking" for f in flags)
    assert all(s.source == "layout_only" and not s.text for d in drafts for s in d.segments)


def test_scan_with_model_ocr_keeps_exact_region_boxes():
    pdf, truth = sd.scanned_script("22CS007", "G", sd.STRONG, ["1"], seed=2)

    def ocr(req):
        n = req.payload["region_count"]
        return {"orientation": "upright", "page_notes": "",
                "regions": [{"region_number": i, "kind": "text", "transcription": f"line {i}", "legible": "yes"}
                            for i in range(1, n + 1)]}

    prov = ScriptedProvider({"ocr_page": ocr})
    drafts, flags, report = pp.analyse_document(pdf, prov)
    segs = drafts[0].segments
    assert report["ocr_pages"] == 1 and segs and all(s.source == "ocr_model" for s in segs)
    # boxes come from the ink, not from the model
    for s in segs:
        best = max(iou((s.box.x, s.box.y, s.box.w, s.box.h), b) for b, _ in truth[0])
        assert best >= 0.5
    # two images were sent: clean + numbered overlay, both at a size the model will not resize
    assert sum(1 for p in prov.calls[0].parts if p.type == "image") == 2


def test_scan_with_invalid_ocr_output_is_retried_then_fails():
    pdf, _ = sd.scanned_script("X", "Y", sd.WEAK, ["1"], seed=4)
    prov = ScriptedProvider({"ocr_page": lambda req: {"orientation": "upright", "page_notes": "", "regions": []}})
    from app.ai.providers.base import ModelOutputError

    with pytest.raises(ModelOutputError):
        pp.analyse_document(pdf, prov)
    assert len(prov.calls) == 3


# ---------------------------------------------------------------- identification


@pytest.mark.parametrize("text,x,expected", [
    ("Q1. A stack is", 0.1, ("1", None, True)),
    ("Ans 2(b) Each step", 0.1, ("2", "b", True)),
    ("Q2 (a) Binary search", 0.1, ("2", "a", True)),
    ("Q3 contd. more", 0.1, ("3", None, True)),
    ("4. Hashing uses", 0.08, ("4", None, False)),
    ("(b) Each step halves", 0.1, ("", "b", False)),
    ("1.5 is a number", 0.1, None),
    ("2023 was a year", 0.1, None),
    ("3 marks are", 0.1, None),
    ("2. indented far right", 0.5, None),
])
def test_label_detection(text, x, expected):
    lb = detect_label(text, NormBox(x, 0.1, 0.5, 0.02))
    if expected is None:
        assert lb is None
    else:
        assert (lb.num, lb.sub, lb.strong) == expected


def test_normalize_question_numbers():
    assert normalize_qnum("Q2(a)") == "2a"
    assert normalize_qnum("3 (ii)") == "3ii"
    assert normalize_qnum("Question 4.") == "4"


def _photo_pdf(px_w: int, px_h: int, page_w: float = 1080, page_h: float = 1440) -> bytes:
    """A PDF whose page is sized like a phone photo (not paper), with one full-page image."""
    import io

    from PIL import Image, ImageDraw

    img = Image.new("RGB", (px_w, px_h), "white")
    d = ImageDraw.Draw(img)
    for y in range(px_h // 10, px_h, px_h // 20):
        d.line([(px_w // 10, y), (px_w * 9 // 10, y)], fill=(60, 60, 140), width=max(1, px_w // 400))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = fitz.open()
    page = doc.new_page(width=page_w, height=page_h)
    page.insert_image(page.rect, stream=buf.getvalue())
    return doc.tobytes()


def test_photo_sized_page_judges_resolution_against_a_sheet_of_paper():
    # 1360 px across a 15-inch page box would be ~91 dpi, but the photo is of an A4 sheet: ~164 dpi.
    _, flags, _ = pp.analyse_document(_photo_pdf(1360, 2048), MockProvider())
    assert "low_resolution" not in {f.code for f in flags}
    _, flags, _ = pp.analyse_document(_photo_pdf(700, 1050), MockProvider())
    assert "low_resolution" in {f.code for f in flags}


def test_margin_rule_does_not_join_handwriting_into_one_region():
    import numpy as np
    from app.pipeline.layout import segment_lines

    ink = np.zeros((1000, 700), dtype=bool)
    ink[:, 72:75] = True
    for y in range(60, 930, 60):
        ink[y:y + 13, 90:450] = True
    regions = segment_lines(ink)
    assert len(regions) == 15
    assert all(r.h < 30 and r.x0 > 75 for r in regions)
    assert ink[:, 72].all()  # no changes to the source
