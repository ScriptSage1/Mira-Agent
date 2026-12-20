"""Marking schemes ("rule sheets"): read the teacher's scheme into draft rubrics.

Drafts are never saved here. The teacher reviews them and applies them through the rubric API,
where the usual validation runs. Marks are copied as written; when a part's criteria do not add
up to the part's marks the draft says so instead of rescaling anything.
"""
from __future__ import annotations

import re
from typing import Any

import pymupdf as fitz

from ..ai import harness
from ..ai.providers.base import ContentPart, ModelError, ModelProvider, PermanentModelError
from ..models import Exam, Question
from ..pipeline.render import png_bytes, render_page
from . import qpaper
from . import rubric as rubric_svc


def norm(number: Any) -> str:
    """'Q1(a)', '1 a', '1.a' and '1a' all become '1a'."""
    s = re.sub(r"[\s\.\(\)\[\]:]", "", str(number)).lower()
    return s[1:] if s.startswith("q") and s[1:2].isdigit() else s


def _questions_block(leaves: list[Question]) -> str:
    return "\n".join(f"{q.number} ({q.max_marks:g} marks): {q.text[:300]}" for q in leaves)


# ---------------------------------------------------------------- heuristic (typed schemes only)

_HEAD = re.compile(r"^\s*Q?\s*(\d{1,2})\s*\(?\s*([a-h]|i{1,3}|iv|vi?)?\s*\)?\s*[\.\):-]?\s+\S", re.IGNORECASE)
_CRIT = re.compile(r"^\s*[-•*–]\s*(.+?)\s*(?:\.{2,}|…+|[-–:])?\s*(\d+(?:\.\d+)?)\s*(?:m|marks?)?\s*$",
                   re.IGNORECASE)


def heuristic_scheme(text: str, numbers: set[str]) -> list[dict[str, Any]]:
    """Headings naming a known part, then '- criterion ... marks' lines."""
    rubrics: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    last: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        h = _HEAD.match(line)
        if h and norm(h.group(1) + (h.group(2) or "")) in numbers and not line.lstrip().startswith(("-", "•", "*")):
            current = {"question_number": h.group(1) + (h.group(2) or "").lower(), "criteria": []}
            rubrics.append(current)
            last = None
            continue
        c = _CRIT.match(line)
        if c and current is not None:
            body = c.group(1).strip()
            last = {"title": body.split(":")[0].strip()[:120] or body[:120], "max_marks": float(c.group(2)),
                    "description": body, "partial_rules": [], "alternatives": ""}
            current["criteria"].append(last)
        elif last is not None:
            last["description"] = f"{last['description']} {line}".strip()
    return [r for r in rubrics if r["criteria"]]


# ---------------------------------------------------------------- drafts


def _clean_criteria(criteria: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for c in criteria:
        mx = float(c.get("max_marks") or 0)
        rules = [{"condition": str(r.get("condition", "")).strip(), "marks": float(r.get("marks") or 0)}
                 for r in c.get("partial_rules") or []]
        out.append({
            "title": str(c.get("title", "")).strip()[:255],
            "max_marks": mx,
            "description": str(c.get("description", "")).strip(),
            "partial_rules": [r for r in rules if r["condition"] and 0 < r["marks"] < mx],
            "alternatives": str(c.get("alternatives", "") or "").strip(),
        })
    return [c for c in out if c["title"] and c["max_marks"] > 0]


def build_drafts(exam: Exam, rubrics: list[dict[str, Any]]) -> dict[str, Any]:
    leaves = sorted(rubric_svc.leaf_questions(exam), key=lambda q: q.order_index)
    by_norm = {norm(q.number): q for q in leaves}
    drafts: dict[str, dict[str, Any]] = {}
    unmatched: list[str] = []
    for r in rubrics:
        q = by_norm.get(norm(r.get("question_number", "")))
        if q is None:
            unmatched.append(str(r.get("question_number", "")))
            continue
        crit = _clean_criteria(r.get("criteria") or [])
        if q.id in drafts:  # the scheme continued a part on another page
            drafts[q.id]["criteria"] += crit
        else:
            drafts[q.id] = {"question_id": q.id, "number": q.number, "question_marks": q.max_marks,
                            "existing_criteria": len(q.criteria), "criteria": crit}
    out = []
    for q in leaves:
        d = drafts.get(q.id)
        if not d:
            continue
        total = sum(c["max_marks"] for c in d["criteria"])
        d["criteria_total"] = total
        d["problems"] = ([] if abs(total - q.max_marks) < 1e-9 else
                         [f"Criteria add up to {total:g}; the part is worth {q.max_marks:g}."])
        out.append(d)
    missing = [q.number for q in leaves if q.id not in drafts]
    return {"rubrics": out, "unmatched": unmatched, "missing": missing}


def extract_scheme(data: bytes, provider: ModelProvider, exam: Exam) -> dict[str, Any]:
    leaves = sorted(rubric_svc.leaf_questions(exam), key=lambda q: q.order_index)
    if not leaves:
        return {"method": "none", "note": "Add the questions before reading the marking scheme.",
                "rubrics": [], "unmatched": [], "missing": [], "general_notes": [], "unreadable": []}
    text, pages, has_text = qpaper.extract_text(data)
    problem = ""
    if not provider.is_mock:
        try:
            req = harness.build_marking_scheme_request(text if has_text else "(scanned marking scheme: see images)",
                                                       _questions_block(leaves))
            vision = provider.supports_vision
            if not has_text and not vision:  # never ask a model about pages it can't see
                raise PermanentModelError("The model in use can't read images.")
            if vision and (not has_text or pages <= 8):
                doc = fitz.open(stream=data, filetype="pdf")
                imgs = [ContentPart("image", image_png=png_bytes(render_page(doc[i], 160))) for i in range(min(pages, 8))]
                doc.close()
                req.parts = imgs + req.parts
            resp = provider.generate(req)
            out = harness.schemas.MarkingSchemeOut.model_validate(resp.data)
            res = build_drafts(exam, [r.model_dump() for r in out.rubrics])
            return {"method": "model", "general_notes": out.general_notes, "unreadable": out.unreadable,
                    "note": "Read automatically. Check every criterion and mark before applying.", **res}
        except ModelError as e:
            problem = str(e)
        except ValueError:
            problem = "The model's answer was not usable."
    if not has_text:
        return {"method": "none", "rubrics": [], "unmatched": [], "missing": [q.number for q in leaves],
                "general_notes": [], "unreadable": [],
                "note": "This marking scheme is a scan or photo. Reading it needs the AI model"
                        + (", which is not configured (demo mode)." if provider.is_mock else f", and reading failed: {problem}")}
    res = build_drafts(exam, heuristic_scheme(text, {norm(q.number) for q in leaves}))
    return {"method": "heuristic", "general_notes": [], "unreadable": [],
            "note": "Split by part numbers and '- criterion ... marks' lines in the text. Check every criterion."
                    + (f" Automatic reading failed: {problem}" if problem else ""),
            **res}
