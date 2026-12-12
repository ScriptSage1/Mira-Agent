"""Stage B — identify which segments answer which question.

Two independent methods are cross-checked:
1. a deterministic label detector ("Q3", "Ans 2(b)", "4.", "(ii)") that follows the student's
   own labels, so out-of-order answers, skipped questions and continuations work naturally;
2. when a real model is configured, a model pass that also understands unlabeled
   continuations and numbered lists inside answers.
Disagreement or low confidence flags the question for teacher review rather than guessing.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..ai import harness
from ..ai.providers.base import ModelError, ModelProvider
from ..models import Question, QuestionAssignment, Segment, Submission
from .coords import NormBox
from .preprocess import Flag

log = logging.getLogger(__name__)

_ROMAN = r"(?:viii|vii|vi|iv|v|ix|x|iii|ii|i)"
_MAIN = re.compile(
    r"^\s*(?P<prefix>(?:q(?:uestion)?|ans(?:wer)?)\s*(?:no\.?|number)?\s*[\.:#\-]?\s*)?"
    r"(?P<num>\d{1,2})(?P<rest>.*)$", re.IGNORECASE | re.DOTALL)
_SUB_AFTER_NUM = re.compile(rf"^\s*[\.\-]?\s*\(?\s*(?P<sub>[a-h]|{_ROMAN})\s*\)", re.IGNORECASE)
_SUB_ONLY = re.compile(rf"^\s*\(?\s*(?P<sub>[a-h]|{_ROMAN})\s*\)\s+\S", re.IGNORECASE)
_CONTD = re.compile(r"\b(contd|cont'd|continued|continuation)\b", re.IGNORECASE)


def normalize_qnum(label: str) -> str:
    s = label.strip().lower()
    s = re.sub(r"^(q(uestion)?|ans(wer)?)\s*(no\.?)?\s*[\.:#\-]?\s*", "", s)
    s = re.sub(r"[\s\.\(\)\[\]:\-]", "", s)
    return s


@dataclass
class Label:
    num: str            # main number, e.g. "2"
    sub: str | None     # sub label, e.g. "a" / "ii"
    strong: bool        # prefixed with Q/Ans or explicit continuation


def detect_label(text: str, box: NormBox) -> Label | None:
    if not text:
        return None
    m = _MAIN.match(text)
    if m:
        rest = m.group("rest")
        if rest and (rest[0].isdigit() or re.match(r"^[\.,]\d", rest)):
            return None  # "2023", "1.5", "3,4" — not a label
        if rest and rest[0].isalpha() and not m.group("prefix"):
            # "2a)" is fine but "2nd", "3 marks" style starts are not labels
            if not _SUB_AFTER_NUM.match(rest):
                return None
        sub_m = _SUB_AFTER_NUM.match(rest or "")
        sub = sub_m.group("sub").lower() if sub_m else None
        strong = bool(m.group("prefix")) or bool(_CONTD.search(text[:40]))
        if not strong:
            # Bare numbers only count near the left margin with a separator right after them.
            if box.x > 0.22 or not re.match(r"^\s*[\.\):\-]|^\s*\(", rest or ""):
                return None
        return Label(m.group("num"), sub, strong)
    s = _SUB_ONLY.match(text)
    if s and box.x < 0.3:
        return Label("", s.group("sub").lower(), False)
    return None


@dataclass
class HeuristicResult:
    assignments: dict[str, list[str]]          # question number (normalised leaf) -> segment keys
    confidence: dict[str, str]
    unassigned: list[str]
    labels_found: int
    strong_labels: int
    notes: list[str] = field(default_factory=list)


def heuristic_assign(segments: list[Segment], leaves: list[Question], parents: dict[str, list[str]]) -> HeuristicResult:
    """``segments`` in reading order. ``parents`` maps a main number to its leaf numbers (normalised)."""
    leaf_nums = {normalize_qnum(q.number) for q in leaves}
    detected = [(s, detect_label(s.text, NormBox(s.x, s.y, s.w, s.h))) for s in segments]
    strong_count = sum(1 for _, lb in detected if lb and lb.strong)
    use_weak = strong_count == 0
    assignments: dict[str, list[str]] = {n: [] for n in leaf_nums}
    confidence: dict[str, str] = {n: "high" for n in leaf_nums}
    unassigned: list[str] = []
    current: str | None = None
    current_main: str | None = None
    labels = 0
    notes: list[str] = []
    for seg, lb in detected:
        if lb is not None and (lb.strong or use_weak or lb.num == ""):
            target: str | None = None
            if lb.num:
                main = lb.num
                if lb.sub and f"{main}{lb.sub}" in leaf_nums:
                    target = f"{main}{lb.sub}"
                elif main in leaf_nums:
                    target = main
                elif main in parents:
                    target = parents[main][0]  # content before the first sub-label → first part
                    if lb.sub is None:
                        confidence[target] = "medium"
                if target:
                    current_main = main
            elif current_main and lb.sub and f"{current_main}{lb.sub}" in leaf_nums:
                target = f"{current_main}{lb.sub}"
            if target:
                labels += 1
                if not lb.strong and lb.num:
                    confidence[target] = "medium" if confidence[target] == "high" else confidence[target]
                current = target
        if current is None:
            unassigned.append(seg.key)
        else:
            assignments[current].append(seg.key)
    if use_weak and labels:
        notes.append("Only unprefixed numbers were found as labels; numbered lists inside answers may be mistaken "
                     "for question labels.")
    return HeuristicResult(assignments, confidence, unassigned, labels, strong_count, notes)


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def identify_submission(db: Session, sub: Submission, provider: ModelProvider) -> list[Flag]:
    flags: list[Flag] = []
    questions = list(db.scalars(select(Question).where(Question.exam_id == sub.exam_id).order_by(Question.order_index)))
    child_ids = {q.parent_id for q in questions if q.parent_id}
    leaves = [q for q in questions if q.id not in child_ids]
    by_id = {q.id: q for q in questions}
    parents: dict[str, list[str]] = {}
    for q in leaves:
        if q.parent_id and q.parent_id in by_id:
            parents.setdefault(normalize_qnum(by_id[q.parent_id].number), []).append(normalize_qnum(q.number))
    segs = list(db.scalars(select(Segment).where(Segment.submission_id == sub.id)
                           .order_by(Segment.page_index, Segment.order_index)))
    content = [s for s in segs if s.kind not in ("header", "crossed_out")]
    leaf_by_num = {normalize_qnum(q.number): q for q in leaves}

    heur = heuristic_assign(content, leaves, parents)
    final: dict[str, list[str]] = dict(heur.assignments)
    conf: dict[str, str] = dict(heur.confidence)
    notes: dict[str, str] = {}
    method = "heuristic"
    unassigned = list(heur.unassigned)

    if len(leaves) == 1 and heur.labels_found == 0:
        only = normalize_qnum(leaves[0].number)
        final = {only: [s.key for s in content]}
        unassigned = []
        conf[only] = "high"

    if not provider.is_mock and content:
        try:
            infos = [harness.SegmentInfo(s.key, s.page_index, s.kind, s.text, NormBox(s.x, s.y, s.w, s.h), s.source)
                     for s in content]
            req = harness.build_identify_request(
                sub.anon_code, [{"number": normalize_qnum(q.number), "text": q.text} for q in leaves], infos,
                {k: v for k, v in heur.assignments.items() if v})
            resp = provider.generate(req)
            out = harness.parse_identify(resp.data, set(leaf_by_num), {s.key for s in content})
            model_map = {n: [] for n in leaf_by_num}
            model_conf = {n: "high" for n in leaf_by_num}
            for a in out.assignments:
                model_map[a.question_number] = a.segment_ids
                model_conf[a.question_number] = a.confidence
                if a.note:
                    notes[a.question_number] = a.note[:300]
            for n in leaf_by_num:
                if heur.labels_found and _jaccard(set(model_map[n]), set(heur.assignments.get(n, []))) < 0.75:
                    model_conf[n] = "low" if model_conf[n] == "low" else "medium"
                    notes[n] = (notes.get(n, "") + " Label detector and model disagreed on this answer's extent.").strip()
            final, conf, method = model_map, model_conf, "model"
            unassigned = out.unassigned_segment_ids
        except ModelError as e:
            log.info("model identification unavailable: %s", e)
            flags.append(Flag("identification_fallback", "warning",
                              "Automatic answer identification used the label detector only."))
        except ValueError as e:  # schema validation failure
            log.info("model identification invalid: %s", e)
            flags.append(Flag("identification_fallback", "warning",
                              "Automatic answer identification used the label detector only."))

    if heur.notes and method == "heuristic":
        for n in final:
            if final[n]:
                notes[n] = heur.notes[0]

    unassigned_text = sum(len(s.text) for s in content if s.key in set(unassigned))
    if unassigned_text > 40:
        flags.append(Flag("unassigned_content", "warning",
                          "Some written content could not be matched to any question; check the question mapping."))
    if content and not any(final.values()):
        flags.append(Flag("no_question_labels", "blocking",
                          "Could not tell which answers belong to which questions. Assign them manually."))

    db.execute(delete(QuestionAssignment).where(QuestionAssignment.submission_id == sub.id))
    for num, q in leaf_by_num.items():
        keys = final.get(num, [])
        c = conf.get(num, "high")
        needs = c != "high" or (method == "heuristic" and bool(heur.notes) and bool(keys))
        db.add(QuestionAssignment(submission_id=sub.id, question_id=q.id, segment_keys=keys, method=method,
                                  confidence=c, needs_review=needs, notes=notes.get(num, "")))
    db.flush()
    return flags
