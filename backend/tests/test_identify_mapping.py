"""Answer mapping (which written content answers which question) must survive imperfect model output and must
never quietly fall back to an unreliable guess before marking."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.ai import harness
from app.ai.providers.base import ModelOutputError
from app.demo import sample_docs as sd
from app.jobs import queue
from app.jobs.worker import drain
from app.models import JobStage, Question, QuestionAssignment, Segment, Submission, SubmissionStatus
from app.pipeline.coords import NormBox
from app.pipeline.identify import heuristic_assign, identify_submission, normalize_qnum
from app.pipeline.preprocess import SegmentDraft, split_at_question_labels
from tests.conftest import ScriptedProvider, follow_labels, keyword_evaluator
from tests.helpers import make_exam, make_user, upload

ORDER = ["1", "2a", "2b", "3", "4"]


def _seg(key: str, text: str, x: float = 0.08) -> Segment:
    page = int(key.split("-")[0][1:]) - 1
    return Segment(key=key, page_index=page, order_index=int(key.split("-s")[1]), kind="text", text=text,
                   x=x, y=0.1, w=0.8, h=0.05, source="ocr_model", legible=True)


def _mapping(**qs):
    return {"assignments": [{"question_number": q, "segment_ids": ids, "confidence": "high", "note": ""}
                            for q, ids in qs.items()], "unassigned_segment_ids": [], "notes": ""}


# ---------------------------------------------------------------- checking the model's mapping


def test_one_invented_segment_id_is_dropped_not_the_whole_mapping():
    keys = {f"p1-s{i}" for i in range(1, 11)}
    data = _mapping(**{"1a": [f"p1-s{i}" for i in range(1, 6)], "1b": [f"p1-s{i}" for i in range(6, 11)] + ["p1-s13"]})
    out = harness.check_identify(data, {"1a", "1b"}, keys)
    assert out.assignments["1b"] == [f"p1-s{i}" for i in range(6, 11)]
    assert out.affected == {"1b"} and out.confidence["1b"] == "low" and out.confidence["1a"] == "high"
    assert "p1-s13" in out.issues[0]


def test_loose_formatting_from_weaker_models_is_understood():
    data = _mapping(**{"Q1(a)": ["[p1-s1]", " p1-s2 "], "Ans 1 b": ["p1-s3"]})
    out = harness.check_identify(data, {"1a", "1b"}, {"p1-s1", "p1-s2", "p1-s3"})
    assert out.assignments == {"1a": ["p1-s1", "p1-s2"], "1b": ["p1-s3"]} and not out.issues


def test_segment_given_twice_stays_with_the_first_and_both_are_flagged():
    keys = {f"p1-s{i}" for i in range(1, 9)}
    data = _mapping(**{"1a": ["p1-s1", "p1-s2", "p1-s3", "p1-s4"], "1b": ["p1-s4", "p1-s5", "p1-s6", "p1-s7", "p1-s8"]})
    out = harness.check_identify(data, {"1a", "1b"}, keys)
    assert "p1-s4" in out.assignments["1a"] and "p1-s4" not in out.assignments["1b"]
    assert out.affected == {"1a", "1b"}


def test_mostly_wrong_output_is_rejected():
    with pytest.raises(harness.IdentifyOutputError):
        harness.check_identify(_mapping(**{"1a": ["x1", "x2", "p1-s1"]}), {"1a"}, {"p1-s1", "p1-s2"})
    with pytest.raises(harness.IdentifyOutputError):
        harness.check_identify(_mapping(**{"9z": ["p1-s1"]}), {"1a"}, {"p1-s1"})
    with pytest.raises(harness.IdentifyOutputError):
        harness.check_identify({"assignments": "nope"}, {"1a"}, {"p1-s1"})


def _infos(n=4):
    return [harness.SegmentInfo(f"p1-s{i}", 0, "text", f"text {i}", NormBox(0.1, 0.1 * i, 0.8, 0.05), "ocr_model")
            for i in range(1, n + 1)]


def test_unusable_output_is_sent_back_for_repair_with_the_reasons():
    replies = iter([_mapping(**{"1a": ["bogus-1", "bogus-2", "p1-s1"]}),
                    _mapping(**{"1a": ["p1-s1", "p1-s2"], "1b": ["p1-s3", "p1-s4"]})])
    prov = ScriptedProvider({"identify_answers": lambda req: next(replies)})
    out = harness.identify_answers(prov, "S-1", [{"number": "1a", "text": ""}, {"number": "1b", "text": ""}],
                                   _infos(), {})
    assert out.assignments["1b"] == ["p1-s3", "p1-s4"] and len(prov.calls) == 2
    assert "bogus-1" in prov.calls[1].parts[0].text  # the repair request names the problem


def test_no_usable_output_raises_after_the_repair_attempts():
    prov = ScriptedProvider({"identify_answers": lambda req: {"oops": True}})
    with pytest.raises(ModelOutputError):
        harness.identify_answers(prov, "S-1", [{"number": "1a", "text": ""}], _infos(), {})
    assert len(prov.calls) == 3


# ---------------------------------------------------------------- the label detector


def _questions():
    nums = ["1", "1a", "1b", "3", "3a", "3b", "6", "6a", "6b"]
    qs = {n: Question(number=n, text="", max_marks=1) for n in nums}
    leaves = [qs[n] for n in nums if len(n) == 2]
    parents = {"1": ["1a", "1b"], "3": ["3a", "3b"], "6": ["6a", "6b"]}
    return leaves, parents


def test_numbered_points_inside_an_answer_are_not_question_labels():
    leaves, parents = _questions()
    segs = [_seg("p7-s1", "1. a) Cohesion: the measure of how well elements belong together."),
            _seg("p8-s1", "3) Temporal - grouped by time."), _seg("p8-s2", "4) Procedural - fixed flow."),
            _seg("p8-s3", "5) Communicational - share data."), _seg("p8-s4", "6) Sequential - output is input."),
            _seg("p9-s1", "1. Content - one module changes another's data."), _seg("p9-s2", "2. Common - global data."),
            _seg("p9-s3", "3. External - outside entity."), _seg("p10-s1", "Object-oriented analysis ..."),
            _seg("p11-s1", "6. b) Given, total time 10000 hrs"), _seg("p12-s1", "3.a) Risk management is ..."),
            _seg("p13-s1", "b) Requirement analysis, prototype, testing", x=0.24)]
    res = heuristic_assign(segs, leaves, parents)
    assert res.assignments["1a"] == ["p7-s1", "p8-s1", "p8-s2", "p8-s3", "p8-s4", "p9-s1", "p9-s2", "p9-s3", "p10-s1"]
    assert res.assignments["6b"] == ["p11-s1"] and res.assignments["3a"] == ["p12-s1"]
    assert res.assignments["3b"] == ["p13-s1"] and res.assignments["6a"] == []
    assert any("numbered point" in n for n in res.notes)


def test_a_bare_number_followed_by_a_part_label_still_starts_a_question():
    leaves, parents = _questions()
    segs = [_seg("p1-s1", "1."), _seg("p1-s2", "a) Cohesion ..."), _seg("p1-s3", "b) OOA ..."),
            _seg("p2-s1", "3."), _seg("p2-s2", "a) Risk ...")]
    res = heuristic_assign(segs, leaves, parents)
    assert res.assignments["1a"] == ["p1-s1", "p1-s2"] and res.assignments["1b"] == ["p1-s3"]
    assert res.assignments["3a"] == ["p2-s1", "p2-s2"]


def test_a_block_holding_two_answers_is_split_at_the_new_label():
    box = NormBox(0.08, 0.05, 0.85, 0.9)
    text = ("b) Verification: built right.\nValidation: right thing built.\n\n4. a) Cost, Effort, Duration, Size\n"
            "They are:\n3) Temporal - grouped by time\n\nb) Software Project Scheduling:\nordering the steps")
    pieces = split_at_question_labels([SegmentDraft(2, "text", text, box, "ocr_model")])
    assert [p.text.split("\n")[0] for p in pieces] == ["b) Verification: built right.",
                                                     "4. a) Cost, Effort, Duration, Size",
                                                     "b) Software Project Scheduling:"]
    assert all(p.box == box for p in pieces)  # no narrower location is invented
    assert "3) Temporal" in pieces[1].text


# ---------------------------------------------------------------- what happens to the script


def _script_with_weak_labels(db):
    t = make_user(db)
    exam = make_exam(db, t)
    upload(db, exam, t, [("22CS001.pdf", sd.typed_script("22CS001", "A", sd.STRONG, ORDER))])
    sub = db.scalar(select(Submission))
    for s in list(db.scalars(select(Segment).where(Segment.submission_id == sub.id))):
        db.delete(s)
    for i, text in enumerate(["1. Stack is LIFO, queue is FIFO.", "2. a) mid = (lo+hi)/2 ...", "1. compare",
                              "2. halve", "3. repeat"], start=1):
        db.add(Segment(submission_id=sub.id, key=f"p1-s{i}", page_index=0, order_index=i, kind="text", text=text,
                       x=0.08, y=0.1 * i, w=0.8, h=0.05, source="ocr_model", legible=True))
    db.commit()
    return t, exam, sub


def test_failed_mapping_with_an_unsure_fallback_stops_for_the_teacher(db):
    _, _, sub = _script_with_weak_labels(db)
    prov = ScriptedProvider({"identify_answers": lambda req: {"garbage": 1}})
    flags = identify_submission(db, sub, prov)
    flag = next(f for f in flags if f.code == "identification_fallback")
    assert flag.severity == "blocking" and "Answer mapping" in flag.message
    # the label detector's guess is kept as a draft for the teacher to check
    assert db.scalars(select(QuestionAssignment).where(QuestionAssignment.submission_id == sub.id)).first()
    # once the teacher has looked at it and chosen to continue, the draft may be used
    sub.attention_acknowledged = True
    flags = identify_submission(db, sub, prov)
    assert next(f for f in flags if f.code == "identification_fallback").severity == "warning"


def test_failed_mapping_with_clear_student_labels_continues_with_a_warning(db, scripted):
    t = make_user(db)
    exam = make_exam(db, t)
    upload(db, exam, t, [("22CS001.pdf", sd.typed_script("22CS001", "A", sd.STRONG, ORDER))])
    sub = db.scalar(select(Submission))

    def fail(req):
        raise ModelOutputError("truncated")
    scripted({"identify_answers": fail, "evaluate_question": keyword_evaluator()})
    queue.enqueue(db, sub, JobStage.preprocess.value)
    db.commit()
    drain()
    db.expire_all()
    sub = db.get(Submission, sub.id)
    assert sub.status in (SubmissionStatus.evaluated.value, SubmissionStatus.needs_review.value)
    assert any(f["code"] == "identification_fallback" and f["severity"] == "warning" for f in sub.flags)


def test_teacher_saving_the_mapping_marks_every_question(client, db, scripted):
    from tests.test_workflow_api import register_teacher, setup_exam
    scripted({"identify_answers": lambda req: {"garbage": 1}, "evaluate_question": keyword_evaluator()})
    register_teacher(client)
    exam_id = setup_exam(client)
    pdf = sd.typed_script("22CS001", "A", sd.STRONG, ORDER)
    sid = client.post(f"/api/exams/{exam_id}/submissions",
                      files=[("files", ("22CS001.pdf", pdf, "application/pdf"))]).json()["results"][0]["submission_id"]
    sub = db.get(Submission, sid)
    db.execute(Segment.__table__.delete().where(Segment.submission_id == sid))
    for i, text in enumerate(["1. Stack is LIFO and queue is FIFO; printer queue", "2. mid point", "3. tree"], 1):
        db.add(Segment(submission_id=sid, key=f"p1-s{i}", page_index=0, order_index=i, kind="text", text=text,
                       x=0.08, y=0.1 * i, w=0.8, h=0.05, source="ocr_model", legible=True))
    sub.status = SubmissionStatus.needs_attention.value
    db.commit()
    qs = {q["number"]: q["id"] for q in client.get(f"/api/exams/{exam_id}").json()["questions"]}
    r = client.put(f"/api/submissions/{sid}/assignments", json={"assignments": {qs["1"]: ["p1-s1"]}})
    assert r.status_code == 200, r.text
    drain()
    ev = client.get(f"/api/submissions/{sid}/evaluation").json()
    assert ev["submission"]["status"] in ("evaluated", "needs_review")
    assert {q["question_number"] for q in ev["questions"]} == {"1", "2a", "2b", "3", "4"}


def test_normalised_numbers_match_between_detector_and_checks():
    assert normalize_qnum("Q1(a)") == harness.normalize_question_number("1.a") == "1a"
    assert follow_labels  # used by the scripted provider when a test gives no mapping handler


# ---------------------------------------------------------------- what is worth the teacher's attention


def test_reader_notes_page_numbers_and_stray_words_are_not_leftover_writing():
    from app.pipeline.identify import written_letters
    noise = [_seg("p8-s13", "[printed barcode]"), _seg("p9-s15", "10"), _seg("p12-s13", "Extra"),
             _seg("p2-s1", "[small boxed handwritten mark in top right, possibly initials [illegible], unreadable]")]
    assert written_letters(noise) == 0
    assert written_letters([_seg("p3-s1", "Coupling is the measure of interdependence between modules.")]) >= 40


def test_a_question_the_student_was_allowed_to_skip_is_not_flagged(db):
    from app.services.evaluation import _skipped_by_choice
    t = make_user(db)
    exam = make_exam(db, t)
    by_id = {q.id: q for q in exam.questions}
    mains = {q.number: q for q in exam.questions if q.parent_id is None}
    q4 = mains["4"]
    three = {mains[n].id for n in ("1", "2", "3")}
    assert not _skipped_by_choice(exam, q4, by_id, three)  # no answering rule: every question is expected
    exam.answer_count = 3
    assert _skipped_by_choice(exam, q4, by_id, three)
    assert not _skipped_by_choice(exam, q4, by_id, {mains["1"].id, mains["2"].id})  # one answer short
