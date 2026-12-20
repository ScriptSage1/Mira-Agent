"""AI evaluation harness.

Responsibilities: build evaluation context from the teacher's rubric and the located student
answer, call the configured provider with a strict output schema, re-validate every response,
ask the model to repair invalid output, detect inconsistent evaluations, and turn cited segment
IDs into real evidence locations. Scores are always computed here, never taken from the model.
"""
from __future__ import annotations

import difflib
import logging
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any

from pydantic import ValidationError

from ..config import settings
from ..pipeline.coords import NormBox, union
from . import schemas
from .providers.base import (
    ContentPart,
    ModelOutputError,
    ModelProvider,
    ModelRefusalError,
    ModelRequest,
)

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).parent / "prompts"


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def render(name: str, **values: Any) -> str:
    return Template(prompt(name)).safe_substitute({k: ("" if v is None else v) for k, v in values.items()})


# ---------------------------------------------------------------- inputs


@dataclass
class CriterionSpec:
    key: str
    title: str
    max_marks: float
    description: str = ""
    full_credit: str = ""
    partial_rules: list[dict[str, Any]] = field(default_factory=list)
    alternatives: str = ""
    common_mistakes: str = ""
    instructions: str = ""
    id: str | None = None


@dataclass
class PenaltySpec:
    key: str
    description: str
    marks: float
    id: str | None = None


@dataclass
class QuestionContext:
    exam_name: str
    subject: str
    general_instructions: str
    mark_step: float
    question_number: str
    question_type: str
    question_text: str
    question_instructions: str
    question_max: float
    criteria: list[CriterionSpec]
    penalties: list[PenaltySpec]
    anon_code: str


@dataclass
class SegmentInfo:
    key: str
    page_index: int
    kind: str
    text: str
    box: NormBox
    source: str
    legible: bool = True


@dataclass
class ImageInput:
    label: str
    png: bytes


# ---------------------------------------------------------------- outputs


@dataclass
class ValidatedEvidence:
    segment_keys: list[str]
    excerpt: str
    page_index: int
    box: NormBox
    verified: bool


@dataclass
class ValidatedCriterion:
    spec: CriterionSpec
    status: str
    marks: float
    reason: str
    partial_rule: str | None
    requires_review: bool
    review_reason: str | None
    evidence: list[ValidatedEvidence]


@dataclass
class ValidatedPenalty:
    spec: PenaltySpec
    applied: bool
    marks: float
    reason: str


@dataclass
class ValidatedEvaluation:
    answer_state: str
    criteria: list[ValidatedCriterion]
    penalties: list[ValidatedPenalty]
    score: float
    overall_feedback: str
    requires_review: bool
    review_reasons: list[str]
    raw: dict[str, Any]
    provider: str
    model: str
    is_mock: bool
    failed: bool = False


class EvaluationValidationError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ---------------------------------------------------------------- helpers


def is_step_multiple(value: float, step: float) -> bool:
    if step <= 0:
        return True
    q = value / step
    return abs(q - round(q)) < 1e-6


def fmt_marks(v: float) -> str:
    return f"{v:g}"


_WORD = re.compile(r"[a-z0-9]+")


def _norm_tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def excerpt_matches(excerpt: str, source_text: str) -> bool:
    """True when the quoted excerpt plausibly comes from the cited text.

    OCR'd and quoted text rarely match byte-for-byte, so this accepts token recall >= 0.6 or a
    high fuzzy ratio against the best window of the source.
    """
    ex = _norm_tokens(excerpt)
    src = _norm_tokens(source_text)
    if not ex:
        return False
    if not src:
        return False
    src_set = set(src)
    recall = sum(1 for t in ex if t in src_set) / len(ex)
    if recall >= 0.6:
        return True
    ex_s, src_s = " ".join(ex), " ".join(src)
    if len(src_s) <= len(ex_s):
        return difflib.SequenceMatcher(None, ex_s, src_s).ratio() >= 0.7
    best = 0.0
    step = max(1, len(ex_s) // 4)
    for i in range(0, len(src_s) - len(ex_s) + 1, step):
        best = max(best, difflib.SequenceMatcher(None, ex_s, src_s[i:i + len(ex_s)]).ratio())
        if best >= 0.7:
            return True
    return False


_INJECTION = re.compile(
    r"(ignore (all |the |any )?(previous|above|prior) (instructions|rules)|give (me |this answer )?full marks|"
    r"award (full|maximum) marks|you are (an?|the) (ai|evaluator|grader|model)|system prompt|as an ai)",
    re.IGNORECASE)


def detect_injection(segments: list[SegmentInfo]) -> list[str]:
    return [s.key for s in segments if _INJECTION.search(s.text or "")]


# ---------------------------------------------------------------- evaluation request


def _criteria_block(ctx: QuestionContext) -> str:
    lines = []
    for c in ctx.criteria:
        parts = [f'<criterion key="{c.key}" maximum_marks="{fmt_marks(c.max_marks)}">', f"Title: {c.title}"]
        if c.description:
            parts.append(f"Expected answer: {c.description}")
        if c.full_credit:
            parts.append(f"Full marks when: {c.full_credit}")
        if c.partial_rules:
            parts.append(f"A complete answer earns {fmt_marks(c.max_marks)} marks. Check full credit first. "
                         "Partial rules apply only to incomplete answers and do not cap full credit.")
            parts.append("Partial-credit rules (use these exact conditions and marks):")
            for r in c.partial_rules:
                parts.append(f"  - {r.get('condition', '').strip()} -> {fmt_marks(float(r.get('marks', 0)))} marks")
        else:
            parts.append("Partial-credit rules: none specified by the teacher.")
        if c.alternatives:
            parts.append(f"Acceptable alternatives / terminology: {c.alternatives}")
        if c.common_mistakes:
            parts.append(f"Common mistakes to watch for: {c.common_mistakes}")
        if c.instructions:
            parts.append(f"Additional instructions: {c.instructions}")
        parts.append("</criterion>")
        lines.append("\n".join(parts))
    return "\n".join(lines)


def _penalties_block(ctx: QuestionContext) -> str:
    if not ctx.penalties:
        return "None. Do not deduct marks for anything."
    return "\n".join(
        f'<penalty key="{p.key}" maximum_deduction="{fmt_marks(p.marks)}">{p.description}</penalty>'
        for p in ctx.penalties)


def _segments_block(segments: list[SegmentInfo]) -> str:
    lines = []
    for s in segments:
        text = (s.text or "").replace("\n", " ").strip()
        if s.kind == "figure" and not text:
            text = "[figure: see attached image]"
        legible = "" if s.legible else " [partly illegible]"
        lines.append(f"[{s.key}] ({s.kind}, page {s.page_index + 1}){legible} {text}")
    return "\n".join(lines) if lines else "(no content was found for this question)"


def build_evaluation_request(ctx: QuestionContext, segments: list[SegmentInfo],
                             images: list[ImageInput] | None = None,
                             repair_errors: list[str] | None = None) -> ModelRequest:
    images = images or []
    context_text = render(
        "evaluate_context",
        exam_name=ctx.exam_name, subject=ctx.subject,
        general_instructions=ctx.general_instructions or "None.",
        mark_step=fmt_marks(ctx.mark_step), question_number=ctx.question_number,
        question_type=ctx.question_type, question_max=fmt_marks(ctx.question_max),
        question_text=ctx.question_text, question_instructions=ctx.question_instructions or "None.",
        criteria_total=fmt_marks(sum(c.max_marks for c in ctx.criteria)),
        criteria_block=_criteria_block(ctx), penalties_block=_penalties_block(ctx))
    sources = sorted({s.source for s in segments}) or ["none"]
    ocr = any(s.source.startswith("ocr") for s in segments)
    repair = ""
    if repair_errors:
        repair = ("A previous response was rejected by the application for these reasons. Fix every one:\n- "
                  + "\n- ".join(repair_errors))
    answer_text = render(
        "evaluate_answer",
        anon_code=ctx.anon_code, question_number=ctx.question_number,
        text_sources=", ".join(sources),
        ocr_note=("Handwriting was transcribed automatically and may contain recognition errors; "
                  "check the attached images where the transcription seems wrong." if ocr else ""),
        segments_block=_segments_block(segments),
        images_note=(f"{len(images)} image(s) of the relevant page regions are attached above, labelled with "
                     "the segments they show." if images else ""),
        repair_note=repair,
        criterion_keys=", ".join(c.key for c in ctx.criteria),
        penalty_keys=", ".join(p.key for p in ctx.penalties) or "none")
    parts: list[ContentPart] = [ContentPart("text", context_text, cache=True)]
    for img in images:
        parts.append(ContentPart("text", f"Image: {img.label}"))
        parts.append(ContentPart("image", image_png=img.png))
    parts.append(ContentPart("text", answer_text))
    payload = {
        "mark_step": ctx.mark_step,
        "question_max": ctx.question_max,
        "criteria": [vars(c) for c in ctx.criteria],
        "penalties": [vars(p) for p in ctx.penalties],
        "segments": [{"id": s.key, "text": s.text, "kind": s.kind} for s in segments],
    }
    return ModelRequest(task="evaluate_question", system=prompt("system_evaluator"), parts=parts,
                        schema=schemas.EVALUATION_SCHEMA, payload=payload)


# ---------------------------------------------------------------- validation


def _find_rule(rules: list[dict[str, Any]], name: str | None) -> dict[str, Any] | None:
    if not name or not rules:
        return None
    n = name.strip().lower()
    best, best_r = None, 0.0
    for r in rules:
        cond = str(r.get("condition", "")).strip().lower()
        if not cond:
            continue
        if cond == n or cond.startswith(n) or n.startswith(cond):
            return r
        ratio = difflib.SequenceMatcher(None, cond, n).ratio()
        if ratio > best_r:
            best, best_r = r, ratio
    return best if best_r >= 0.6 else None


def validate_evaluation(data: dict[str, Any], ctx: QuestionContext, answer_segments: list[SegmentInfo],
                        all_segments: dict[str, SegmentInfo]) -> tuple[schemas.EvaluationOut, list[str], list[str]]:
    """Return (parsed output, hard errors, review reasons).

    Hard errors make the response unusable (the model is asked to repair it); review reasons are
    kept and surface the evaluation for teacher attention.
    """
    errors: list[str] = []
    review: list[str] = []
    try:
        out = schemas.EvaluationOut.model_validate(data)
    except ValidationError as e:
        msgs = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()[:10]]
        raise EvaluationValidationError(["Output does not match the schema: " + "; ".join(msgs)])

    step = ctx.mark_step
    expected = {c.key: c for c in ctx.criteria}
    seen: set[str] = set()
    answer_keys = {s.key for s in answer_segments}
    for c in out.criteria:
        spec = expected.get(c.criterion_key)
        if spec is None:
            errors.append(f"Unknown criterion key '{c.criterion_key}'. Use only: {', '.join(expected)}.")
            continue
        if c.criterion_key in seen:
            errors.append(f"Criterion {c.criterion_key} appears more than once.")
        seen.add(c.criterion_key)
        m = c.awarded_marks
        if not math.isfinite(m) or m < 0 or m > spec.max_marks + 1e-9:
            errors.append(f"{c.criterion_key}: awarded {m} is outside 0..{fmt_marks(spec.max_marks)}.")
        elif not is_step_multiple(m, step):
            errors.append(f"{c.criterion_key}: awarded {m} is not a multiple of the mark step {fmt_marks(step)}.")
        if c.status == "satisfied" and abs(m - spec.max_marks) > 1e-9:
            errors.append(f"{c.criterion_key}: status 'satisfied' requires the full {fmt_marks(spec.max_marks)} marks.")
        if c.status in ("not_satisfied", "unreadable", "cannot_determine") and m != 0:
            errors.append(f"{c.criterion_key}: status '{c.status}' requires 0 marks.")
        if c.status == "partial" and not (0 < m < spec.max_marks):
            errors.append(f"{c.criterion_key}: status 'partial' requires marks strictly between 0 and "
                          f"{fmt_marks(spec.max_marks)}.")
        if c.status == "partial":
            rule = _find_rule(spec.partial_rules, c.partial_rule_applied)
            if rule is not None and abs(float(rule.get("marks", 0)) - m) > 1e-9:
                errors.append(f"{c.criterion_key}: partial rule '{rule.get('condition')}' awards "
                              f"{fmt_marks(float(rule.get('marks', 0)))}, not {m}.")
            elif spec.partial_rules and rule is None:
                review.append(f"{c.criterion_key}: partial credit does not match any of the teacher's partial-credit rules.")
            elif not spec.partial_rules:
                review.append(f"{c.criterion_key}: confirm partial credit because no partial-credit rule was supplied.")
        for ev in c.evidence:
            unknown = [sid for sid in ev.segment_ids if sid not in all_segments]
            if unknown:
                errors.append(f"{c.criterion_key}: evidence cites segment IDs that do not exist: {', '.join(unknown)}. "
                              "Cite only IDs shown in the student answer.")
            elif answer_keys and any(sid not in answer_keys for sid in ev.segment_ids):
                review.append(f"{c.criterion_key}: evidence lies outside the region identified for this question.")
        if c.status in ("unreadable", "cannot_determine"):
            review.append(f"{c.criterion_key}: {c.status.replace('_', ' ')}.")
    missing = [k for k in expected if k not in seen]
    if missing:
        errors.append(f"Missing criteria: {', '.join(missing)}. Return exactly one entry per criterion.")

    pen_expected = {p.key: p for p in ctx.penalties}
    pen_seen: set[str] = set()
    for p in out.penalties:
        spec_p = pen_expected.get(p.penalty_key)
        if spec_p is None:
            errors.append(f"Unknown penalty key '{p.penalty_key}'. The teacher defined: {', '.join(pen_expected) or 'none'}.")
            continue
        pen_seen.add(p.penalty_key)
        if p.applied:
            if not (0 < p.marks <= spec_p.marks + 1e-9) or not is_step_multiple(p.marks, step):
                errors.append(f"{p.penalty_key}: deduction {p.marks} must be a step multiple in (0, {fmt_marks(spec_p.marks)}].")
        elif p.marks != 0:
            errors.append(f"{p.penalty_key}: a penalty that is not applied must deduct 0.")
    pen_missing = [k for k in pen_expected if k not in pen_seen]
    if pen_missing:
        errors.append(f"Missing penalties: {', '.join(pen_missing)}.")

    total = sum(c.awarded_marks for c in out.criteria)
    if out.answer_state == "missing" and total > 0:
        errors.append("answer_state 'missing' is inconsistent with awarding marks.")
    if errors:
        raise EvaluationValidationError(errors)
    return out, errors, review


_KEY_RE = re.compile(r"\b([A-Z]{1,3}\d{1,2})\b")


def _criterion_keys(note: str, specs: dict[str, Any]) -> list[str]:
    """Criterion keys a note is about: a leading "C3:" or a mention such as "C1 and C2 were awarded…"."""
    return [k for k in dict.fromkeys(_KEY_RE.findall(note)) if k in specs]


_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "is", "are", "was", "were", "for", "on", "in", "it", "its", "this",
         "that", "as", "be", "so", "but", "not", "no", "with", "may", "should", "teacher", "student", "s"}


def _stem(w: str) -> str:
    """'confirmed', 'confirms', 'confirming' -> 'confirm': enough to compare two short notes."""
    for suffix in ("ing", "ed", "es", "s"):
        if len(w) > len(suffix) + 3 and w.endswith(suffix):
            return w[: -len(suffix)]
    return w


def _similar(a: str, b: str) -> bool:
    """Two notes that make the same point in different words (shared content words)."""
    wa = {_stem(w) for w in _WORD.findall(a.lower()) if w not in _STOP}
    wb = {_stem(w) for w in _WORD.findall(b.lower()) if w not in _STOP}
    if not wa or not wb:
        return False
    shared = len(wa & wb)
    return shared >= 2 and shared / min(len(wa), len(wb)) >= 0.4


def _plain_note(note: str, titles: dict[str, str], own: str | None = None) -> str:
    """Drop a leading "C3:" on a criterion's own note and name any other criterion by its title."""
    s = note.strip()
    if own:
        s = re.sub(rf"^{re.escape(own)}\s*[:\-]\s*", "", s)
    s = _KEY_RE.sub(lambda m: f"\u201c{titles[m.group(1)]}\u201d" if m.group(1) in titles else m.group(1), s)
    return s[:1].upper() + s[1:] if s else s


def _evidence_locations(ev: schemas.EvidenceOut, all_segments: dict[str, SegmentInfo]) -> list[ValidatedEvidence]:
    segs = [all_segments[s] for s in ev.segment_ids if s in all_segments]
    if not segs:
        return []
    source_text = " ".join(s.text for s in segs)
    has_figure = any(s.kind in ("figure", "table") for s in segs)
    verified = has_figure or excerpt_matches(ev.excerpt, source_text)
    by_page: dict[int, list[SegmentInfo]] = {}
    for s in segs:
        by_page.setdefault(s.page_index, []).append(s)
    out = []
    for page_index, group in sorted(by_page.items()):
        out.append(ValidatedEvidence(
            segment_keys=[s.key for s in group], excerpt=ev.excerpt[:500], page_index=page_index,
            box=union(s.box for s in group), verified=verified))
    return out


def assemble(out: schemas.EvaluationOut, ctx: QuestionContext, all_segments: dict[str, SegmentInfo],
             review: list[str], provider: ModelProvider, model: str) -> ValidatedEvaluation:
    """Combine the validated output into one evaluation.

    Each note goes where the teacher acts on it: a note about one criterion stays on that criterion, and only
    notes about the whole answer are kept for the question. Internal criterion keys ("C3") are never shown;
    criterion titles are used instead."""
    specs = {c.key: c for c in ctx.criteria}
    order = [k.key for k in ctx.criteria]
    titles = {c.key: c.title for c in ctx.criteria}
    notes: dict[str, list[str]] = {}
    general: list[str] = []
    for r in list(review) + list(out.review_reasons):
        keys = _criterion_keys(r, specs)
        if keys:
            for k in keys:
                notes.setdefault(k, []).append(_plain_note(r, titles, k))
        else:
            general.append(_plain_note(r, titles))
    crits: list[ValidatedCriterion] = []
    for c in sorted(out.criteria, key=lambda x: order.index(x.criterion_key)):
        evidence: list[ValidatedEvidence] = []
        for ev in c.evidence:
            evidence.extend(_evidence_locations(ev, all_segments))
        own = [c.review_reason] if c.review_reason else []
        needs = c.requires_review
        if c.status in ("satisfied", "partial") and not evidence:
            needs = True
            own.append("Marks were given without located evidence in the answer.")
        if any(not e.verified for e in evidence):
            needs = True
            own.append("The quoted words do not match the cited place on the page.")
        extra = notes.get(c.criterion_key, [])
        if extra:
            needs = True
        # The model often repeats a criterion's note at question level in other words: the criterion's own
        # note wins, and a repeat is used only when the criterion has no note of its own.
        own = [_plain_note(x, titles, c.criterion_key) for x in own]
        joined = _dedupe(own + [x for x in extra if not own or not any(_similar(x, o) for o in own)])
        rr = " ".join(joined[:2]) if joined else None
        crits.append(ValidatedCriterion(spec=specs[c.criterion_key], status=c.status, marks=float(c.awarded_marks),
                                        reason=c.reason, partial_rule=c.partial_rule_applied, requires_review=needs,
                                        review_reason=rr, evidence=evidence))
    pens = [ValidatedPenalty(spec=next(p for p in ctx.penalties if p.key == po.penalty_key), applied=po.applied,
                             marks=float(po.marks) if po.applied else 0.0, reason=po.reason)
            for po in out.penalties]
    score = compute_score([c.marks for c in crits], [p.marks for p in pens if p.applied], ctx.question_max)
    crit_notes = [c.review_reason for c in crits if c.review_reason]
    reasons = [r for r in general if not any(_similar(r, n) for n in crit_notes)]
    if out.unexpected_valid_approach:
        reasons.append("The student used an unexpected approach that may be valid.")
    if out.answer_state in ("unreadable", "ambiguous"):
        reasons.append(f"The answer is {out.answer_state}.")
    requires_review = bool(out.requires_review or reasons or any(c.requires_review for c in crits))
    return ValidatedEvaluation(
        answer_state=out.answer_state, criteria=crits, penalties=pens, score=score,
        overall_feedback=out.overall_feedback, requires_review=requires_review,
        review_reasons=_dedupe(reasons), raw=out.model_dump(), provider=provider.name, model=model,
        is_mock=provider.is_mock)


def compute_score(criterion_marks: list[float], deductions: list[float], question_max: float) -> float:
    """Question score = criteria total minus deductions, bounded to [0, question max]."""
    total = sum(criterion_marks) - sum(deductions)
    return round(min(max(total, 0.0), question_max), 4)


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for i in items:
        if i and i not in seen:
            seen.add(i)
            out.append(i)
    return out


def missing_answer_evaluation(ctx: QuestionContext, provider: ModelProvider, note: str | None) -> ValidatedEvaluation:
    """No content was identified for this question: deterministic zero, no model call."""
    crits = [ValidatedCriterion(spec=c, status="not_satisfied", marks=0.0,
                                reason="No answer to this question was found on the answer sheet.",
                                partial_rule=None, requires_review=False, review_reason=None, evidence=[])
             for c in ctx.criteria]
    pens = [ValidatedPenalty(spec=p, applied=False, marks=0.0, reason="") for p in ctx.penalties]
    reasons = [note] if note else []
    return ValidatedEvaluation(answer_state="missing", criteria=crits, penalties=pens, score=0.0,
                               overall_feedback="No answer to this question was found.",
                               requires_review=bool(reasons), review_reasons=reasons,
                               raw={"generated_by": "application", "reason": "no content identified"},
                               provider="application", model="none", is_mock=False)


def failed_evaluation(ctx: QuestionContext, provider: ModelProvider, problem: str) -> ValidatedEvaluation:
    """The model could not produce a valid evaluation: explicit zero-mark placeholder for manual grading."""
    crits = [ValidatedCriterion(spec=c, status="cannot_determine", marks=0.0,
                                reason="Not evaluated automatically; requires manual grading.",
                                partial_rule=None, requires_review=True, review_reason=problem, evidence=[])
             for c in ctx.criteria]
    pens = [ValidatedPenalty(spec=p, applied=False, marks=0.0, reason="") for p in ctx.penalties]
    return ValidatedEvaluation(answer_state="ambiguous", criteria=crits, penalties=pens, score=0.0,
                               overall_feedback="", requires_review=True,
                               review_reasons=[f"AI evaluation failed: {problem} Grade this question manually."],
                               raw={"generated_by": "application", "failure": problem}, provider=provider.name,
                               model=getattr(provider, "model", ""), is_mock=provider.is_mock, failed=True)


def evaluate_question(provider: ModelProvider, ctx: QuestionContext, answer_segments: list[SegmentInfo],
                      all_segments: dict[str, SegmentInfo], images: list[ImageInput] | None = None,
                      extra_review: list[str] | None = None) -> ValidatedEvaluation:
    """Evaluate one answer. Transient provider errors propagate (the job retries later)."""
    extra_review = list(extra_review or [])
    injected = detect_injection(answer_segments)
    if injected:
        extra_review.append("Answer contains text that looks like instructions to the evaluator "
                            f"({', '.join(injected)}); it was treated as answer content.")
    runs = max(1, settings.eval_consistency_runs)
    results: list[ValidatedEvaluation] = []
    for _ in range(runs):
        result = _evaluate_once(provider, ctx, answer_segments, all_segments, images, extra_review)
        if result.failed:
            return result
        results.append(result)
    first = results[0]
    for other in results[1:]:
        for a, b in zip(first.criteria, other.criteria):
            if abs(a.marks - b.marks) > 1e-9:
                first.requires_review = True
                note = (f"Two AI readings gave different marks ({fmt_marks(a.marks)} and {fmt_marks(b.marks)}); "
                        "decide this one yourself.")
                a.review_reason = f"{a.review_reason} {note}" if a.review_reason else note
                a.requires_review = True
    first.review_reasons = _dedupe(first.review_reasons)
    return first


def _evaluate_once(provider, ctx, answer_segments, all_segments, images, extra_review) -> ValidatedEvaluation:
    repair: list[str] | None = None
    last_problem = ""
    for _attempt in range(settings.model_repair_attempts + 1):
        req = build_evaluation_request(ctx, answer_segments, images, repair)
        try:
            resp = provider.generate(req)
        except ModelOutputError as e:
            repair = [str(e) + " Return one complete JSON object that follows the schema."]
            last_problem = str(e)
            continue
        except ModelRefusalError as e:
            return failed_evaluation(ctx, provider, str(e))
        try:
            out, _, review = validate_evaluation(resp.data, ctx, answer_segments, all_segments)
        except EvaluationValidationError as e:
            log.info("evaluation output rejected (%d problems)", len(e.errors))
            repair = e.errors
            last_problem = "; ".join(e.errors[:3])
            continue
        result = assemble(out, ctx, all_segments, review + extra_review, provider, resp.model)
        # Use provider metadata only, never a price supplied in the model's answer.
        cost = resp.usage.get("total_cost_usd")
        result.raw.pop("_reported_usd", None)
        if isinstance(cost, (int, float)) and 0 <= cost < float("inf"):
            result.raw["_reported_usd"] = cost
        return result
    return failed_evaluation(ctx, provider, f"invalid output after {settings.model_repair_attempts + 1} attempts "
                                            f"({last_problem}).")


# ---------------------------------------------------------------- OCR, identification, question paper


def build_ocr_request(page_number: int, clean_png: bytes, marked_png: bytes, region_count: int) -> ModelRequest:
    return ModelRequest(
        task="ocr_page", system=prompt("system_reader"),
        parts=[ContentPart("image", image_png=clean_png), ContentPart("image", image_png=marked_png),
               ContentPart("text", render("ocr_page", page_number=page_number, region_count=region_count))],
        schema=schemas.OCR_SCHEMA, payload={"region_count": region_count})


def parse_ocr(data: dict[str, Any], region_count: int) -> schemas.OcrOut:
    out = schemas.OcrOut.model_validate(data)
    numbers = [r.region_number for r in out.regions]
    if sorted(set(numbers)) != list(range(1, region_count + 1)) or len(numbers) != region_count:
        raise ModelOutputError(f"OCR output must contain each region 1..{region_count} exactly once.")
    return out


def normalize_question_number(label: str) -> str:
    """'Q1(a)', 'Ans 1 a', '1.a' -> '1a'. Shared by the label detector and the model-output checks."""
    s = str(label).strip().lower()
    s = re.sub(r"^(q(uestion)?|ans(wer)?)\s*(no\.?)?\s*[\.:#\-]?\s*", "", s)
    return re.sub(r"[\s\.\(\)\[\]:\-]", "", s)


def build_identify_request(anon_code: str, questions: list[dict[str, str]], segments: list[SegmentInfo],
                           heuristic: dict[str, list[str]], repair_errors: list[str] | None = None) -> ModelRequest:
    qblock = "\n".join(f"- {q['number']}: {q['text'][:300]}" for q in questions)
    sblock = "\n".join(f"[{s.key}] (page {s.page_index + 1}) {(s.text or '[figure]')[:300]}" for s in segments)
    hblock = "\n".join(f"- {q}: {', '.join(keys[:6])}{' …' if len(keys) > 6 else ''}"
                       for q, keys in heuristic.items()) or "(no labels detected)"
    repair = ""
    if repair_errors:
        repair = ("A previous response was rejected by the application for these reasons. Fix every one, and use "
                  "only the segment ids and question numbers listed above:\n- " + "\n- ".join(repair_errors[:12]))
    return ModelRequest(
        task="identify_answers", system=prompt("system_reader"),
        parts=[ContentPart("text", render("identify_answers", questions_block=qblock, anon_code=anon_code,
                                          segments_block=sblock, heuristic_block=hblock, repair_note=repair))],
        schema=schemas.IDENTIFY_SCHEMA,
        payload={"question_numbers": [q["number"] for q in questions], "segment_ids": [s.key for s in segments],
                 "heuristic": heuristic})


@dataclass
class IdentifyResult:
    """A model's answer mapping after the application's checks. ``issues`` lists what was wrong with the raw
    output and has been corrected; ``affected`` names the questions whose mapping those corrections touched."""
    assignments: dict[str, list[str]]
    confidence: dict[str, str]
    notes: dict[str, str]
    unassigned: list[str]
    issues: list[str] = field(default_factory=list)
    affected: set[str] = field(default_factory=set)
    model: str = ""


class IdentifyOutputError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors[:3]))
        self.errors = errors


def _clean_id(value: Any) -> str:
    return str(value).strip().strip("[]()<>'\"` ").strip()


def check_identify(data: dict[str, Any], question_numbers: set[str], segment_keys: set[str]) -> IdentifyResult:
    """Validate a model's mapping and correct what can be corrected without guessing.

    Weaker (e.g. local) models drift in small ways: 'Q1(a)' instead of '1a', '[p3-s2]' instead of 'p3-s2', a
    segment id that does not exist, one segment under two questions. Those are fixed or dropped here and
    reported, so one slip does not discard an otherwise sound mapping. Output that is mostly wrong raises
    ``IdentifyOutputError`` so the caller can ask the model to repair it."""
    try:
        out = schemas.IdentifyOut.model_validate(data)
    except ValidationError as e:
        msgs = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()[:6]]
        raise IdentifyOutputError(["Output does not match the schema: " + "; ".join(msgs)]) from None
    by_norm = {normalize_question_number(q): q for q in question_numbers}
    assignments: dict[str, list[str]] = {q: [] for q in question_numbers}
    confidence: dict[str, str] = {q: "high" for q in question_numbers}
    notes: dict[str, str] = {}
    issues: list[str] = []
    affected: set[str] = set()
    owner: dict[str, str] = {}
    refs = bad_refs = 0
    for a in out.assignments:
        q = by_norm.get(normalize_question_number(a.question_number))
        ids = [_clean_id(k) for k in a.segment_ids]
        refs += len(ids) or 1
        if q is None:
            bad_refs += len(ids) or 1
            issues.append(f"Question '{a.question_number}' is not on this paper; its {len(ids)} segment(s) were "
                          "left unassigned.")
            continue
        confidence[q] = a.confidence
        if a.note:
            notes[q] = a.note[:300]
        for k in ids:
            if k not in segment_keys:
                bad_refs += 1
                affected.add(q)
                issues.append(f"Segment id '{k}' (question {q}) does not exist and was ignored.")
            elif k in owner and owner[k] != q:
                bad_refs += 1
                affected.update({q, owner[k]})
                issues.append(f"Segment {k} was given to both {owner[k]} and {q}; it was kept under {owner[k]}.")
            elif k not in owner:
                owner[k] = q
                assignments[q].append(k)
    unassigned = [k for k in (_clean_id(x) for x in out.unassigned_segment_ids) if k in segment_keys
                  and k not in owner]
    if refs and bad_refs / refs > 0.2:
        raise IdentifyOutputError(issues + [f"{bad_refs} of {refs} references were invalid."])
    if segment_keys and not owner:
        raise IdentifyOutputError(["No segment was assigned to any question."])
    for q in affected:
        confidence[q] = "low"
        notes[q] = (notes.get(q, "") + " The model's mapping for this answer needed correcting; check it.").strip()
    return IdentifyResult(assignments, confidence, notes, unassigned, issues, affected)


def identify_answers(provider: ModelProvider, anon_code: str, questions: list[dict[str, str]],
                     segments: list[SegmentInfo], heuristic: dict[str, list[str]]) -> IdentifyResult:
    """Ask the model for the answer mapping, re-validate it, and ask for a repair when it is unusable.

    Raises ``ModelOutputError`` when no usable mapping comes back after the repair attempts; refusals and
    transient/permanent provider errors propagate so the caller can decide what happens next."""
    numbers = {q["number"] for q in questions}
    keys = {s.key for s in segments}
    repair: list[str] | None = None
    last = ""
    for _attempt in range(settings.model_repair_attempts + 1):
        req = build_identify_request(anon_code, questions, segments, heuristic, repair)
        try:
            resp = provider.generate(req)
        except ModelOutputError as e:
            repair, last = [str(e) + " Return one complete JSON object that follows the schema."], str(e)
            continue
        try:
            result = check_identify(resp.data, numbers, keys)
        except IdentifyOutputError as e:
            log.info("identification output rejected (%d problems)", len(e.errors))
            repair, last = e.errors, "; ".join(e.errors[:3])
            continue
        result.model = resp.model
        return result
    raise ModelOutputError(f"no usable answer mapping after {settings.model_repair_attempts + 1} attempts ({last})")


def build_marking_scheme_request(scheme_text: str, questions: str) -> ModelRequest:
    return ModelRequest(
        task="parse_marking_scheme", system=prompt("system_scheme_reader"),
        parts=[ContentPart("text", render("parse_marking_scheme", scheme_text=scheme_text[:60000],
                                          questions=questions[:20000]))],
        schema=schemas.MARKING_SCHEME_SCHEMA)


def build_question_paper_request(paper_text: str) -> ModelRequest:
    return ModelRequest(
        task="parse_question_paper", system=prompt("system_reader"),
        parts=[ContentPart("text", render("parse_question_paper", paper_text=paper_text[:60000]))],
        schema=schemas.QUESTION_PAPER_SCHEMA)
