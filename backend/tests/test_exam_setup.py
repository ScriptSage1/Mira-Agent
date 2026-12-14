"""Setting up an exam from documents: photos of papers, missing main questions, answering rules
and reading the teacher's marking scheme into rubrics."""
from __future__ import annotations

import io
from types import SimpleNamespace

import pymupdf as fitz
import pytest
from PIL import Image
from sqlalchemy import inspect

from app.db import _add_missing_columns, get_engine
from app.models import Exam, Question
from app.services import choice, qpaper, scheme, scoring
from app.services import rubric as rubric_svc

PARTS = [("1a", "1", 3), ("1b", "1", 2), ("2a", "2", 3), ("2b", "2", 2), ("3a", "3", 3), ("3b", "3", 2),
         ("4a", "4", 3), ("4b", "4", 2), ("5a", "5", 3), ("5b", "5", 2), ("6a", "6", 3), ("6b", "6", 2)]


def _jpeg(w=300, h=200, orientation=None) -> bytes:
    im = Image.new("RGB", (w, h), "white")
    buf = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        im.save(buf, "JPEG", exif=exif)
    else:
        im.save(buf, "JPEG")
    return buf.getvalue()


def _text_pdf(lines: list[str]) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 50
    for line in lines:
        page.insert_text((50, y), line, fontsize=10)
        y += 14
    return doc.tobytes()


# ---------------------------------------------------------------- photos


def test_photo_becomes_an_upright_one_page_pdf():
    pdf = qpaper.as_pdf(_jpeg(300, 200, orientation=6))  # phone photo stored sideways, rotate on display
    doc = fitz.open(stream=pdf, filetype="pdf")
    assert doc.page_count == 1
    r = doc[0].rect
    assert r.height > r.width  # EXIF rotation applied: portrait page
    assert qpaper.as_pdf(pdf) == pdf  # PDFs pass through untouched


def test_other_files_are_refused():
    with pytest.raises(ValueError):
        qpaper.as_pdf(b"hello, not a document")


def test_question_paper_upload_accepts_a_photo(client):
    _register(client)
    exam_id = _exam(client)
    r = client.post(f"/api/exams/{exam_id}/question-paper", files={"file": ("paper.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["has_text"] is False
    pdf = client.get(f"/api/exams/{exam_id}/question-paper")
    assert pdf.content.startswith(b"%PDF")
    r = client.post(f"/api/exams/{exam_id}/question-paper", files={"file": ("x.txt", b"plain", "text/plain")})
    assert r.status_code == 415


# ---------------------------------------------------------------- answering rules from the paper text


def test_heuristic_reads_answer_any_and_or_lines():
    text = "\n".join(["Answer Any Four Questions.", "1. Explain cohesion [5]", "(OR)", "2. Explain styles [5]",
                      "3. Risk management [5]", "OR", "4. COCOMO [5]", "5. CFG [5]", "6. Quality [5]"])
    count, groups = qpaper.heuristic_choice(text)
    assert count == 4
    assert groups == [["1", "2"], ["3", "4"]]
    assert qpaper.clean_choice(count, groups + [["9", "1"]], {"1", "2", "3", "4", "5", "6"}) == (
        4, [["1", "2"], ["3", "4"]])


# ---------------------------------------------------------------- adding drafted parts


def test_parts_create_their_main_question_and_sit_under_it(client):
    _register(client)
    exam_id = _exam(client)
    # A teacher added question 1 earlier; the drafts are parts only (as a model reads this paper).
    q1 = client.post(f"/api/exams/{exam_id}/questions", json={"number": "1", "max_marks": 5}).json()
    client.post(f"/api/exams/{exam_id}/questions", json={"number": "1a", "max_marks": 3, "parent_id": q1["id"]})
    drafts = [{"number": n, "parent_number": p, "text": f"Question {n}", "max_marks": m,
               "question_type": "descriptive"} for n, p, m in PARTS]
    r = client.post(f"/api/exams/{exam_id}/questions/bulk",
                    json={"questions": drafts, "answer_count": 4, "choice_groups": [["1", "2"], ["3", "4"], ["5", "6"]]})
    assert r.json()["created"] == 16  # 11 new parts + main questions 2-6 (1 and 1a already existed)
    exam = client.get(f"/api/exams/{exam_id}").json()
    qs = sorted(exam["questions"], key=lambda q: q["order_index"])
    assert [q["number"] for q in qs] == ["1", "1a", "1b", "2", "2a", "2b", "3", "3a", "3b",
                                         "4", "4a", "4b", "5", "5a", "5b", "6", "6a", "6b"]
    by = {q["number"]: q for q in qs}
    assert by["2"]["max_marks"] == 5 and by["2a"]["parent_id"] == by["2"]["id"]
    assert by["1b"]["parent_id"] == by["1"]["id"]
    assert by["3"]["choice_group"] == by["4"]["choice_group"] == "3/4"
    assert exam["answer_count"] == 4
    v = exam["validation"]
    # Three alternatives, so "any four" is impossible: the teacher is told, in numbers.
    assert v["questions_total"] == 15 and v["paper_total"] == 30
    assert any("only 3 choices" in w for w in v["exam_warnings"])
    assert any("at most 15 marks" in e for e in v["exam_errors"])
    # One click fixes it: keep "any four", drop the pairs.
    v = client.put(f"/api/exams/{exam_id}/choice-rules", json={"answer_count": 4, "choice_groups": []}).json()
    assert v["validation"]["questions_total"] == 20 and not v["validation"]["exam_errors"]


def test_main_question_drafted_after_parts(client):
    _register(client)
    exam_id = _exam(client)
    drafts = [{"number": "2a", "parent_number": "2", "max_marks": 3}, {"number": "2b", "parent_number": "2", "max_marks": 2},
              {"number": "2", "parent_number": None, "max_marks": None, "text": "Answer both"}]
    client.post(f"/api/exams/{exam_id}/questions/bulk", json={"questions": drafts})
    qs = sorted(client.get(f"/api/exams/{exam_id}").json()["questions"], key=lambda q: q["order_index"])
    assert [q["number"] for q in qs] == ["2", "2a", "2b"]
    assert qs[0]["max_marks"] == 5 and qs[1]["parent_id"] == qs[0]["id"]


# ---------------------------------------------------------------- counting under the rules


def _paper(answer_count=None, groups=()) -> Exam:
    exam = Exam(name="x", max_marks=20, mark_step=0.5, instructions="")
    for i in range(1, 7):
        exam.questions.append(Question(id=f"m{i}", number=str(i), order_index=i * 3, max_marks=5))
    for n, p, m in PARTS:
        exam.questions.append(Question(id=f"p{n}", number=n, parent_id=f"m{p}", order_index=int(p) * 3 + 1, max_marks=m))
    choice.set_rules(exam, answer_count, groups)
    return exam


def test_best_four_of_six_count():
    exam = _paper(answer_count=4)
    assert choice.max_achievable(exam) == 20
    scores = {"1a": 3, "1b": 2, "2a": 1, "3a": 2, "4a": 3, "4b": 1, "5a": 0.5, "6a": 3, "6b": 2}
    qes = [SimpleNamespace(question_id=f"p{n}", final_score=s, ai_score=s) for n, s in scores.items()]
    # Mains: 1=5, 2=1, 3=2, 4=4, 5=0.5, 6=5 -> best four 5+5+4+2
    assert scoring.counted_total(exam, qes, "final_score") == 16


def test_or_pairs_count_the_better_answer():
    exam = _paper(groups=[["1", "2"], ["3", "4"], ["5", "6"]])
    assert choice.max_achievable(exam) == 15
    qes = [SimpleNamespace(question_id="p1a", final_score=2, ai_score=2),
           SimpleNamespace(question_id="p2a", final_score=3, ai_score=3),   # answered both: better one counts
           SimpleNamespace(question_id="p4b", final_score=2, ai_score=2),
           SimpleNamespace(question_id="p5a", final_score=1, ai_score=1)]
    assert scoring.counted_total(exam, qes, "final_score") == 3 + 2 + 1
    assert choice.describe(exam) == "alternatives 1 or 2, 3 or 4, 5 or 6"


def test_without_rules_everything_counts():
    exam = _paper()
    assert not choice.has_rules(exam)
    v = rubric_svc.validate_exam(exam)
    assert v["questions_total"] == 30 and any("examination maximum is 20" in e for e in v["exam_errors"])


# ---------------------------------------------------------------- marking scheme


SCHEME = ["Rule sheet", "1(a) Cohesion & coupling 3M",
          "- Cohesion: how well a module's parts do one task .... 0.5",
          "- Levels, worst to best: coincidental to functional .... 1",
          "- Coupling defined .... 0.5", "- Coupling types .... 0.5", "- High cohesion, low coupling, why .... 0.5",
          "1(b) Object-oriented analysis 2M", "- Purpose .... 0.5", "- Core concepts .... 0.5",
          "  class, attributes, operations", "- Steps .... 0.5", "- Models .... 1"]


def test_typed_scheme_becomes_draft_rubrics_and_applies(client):
    _register(client)
    exam_id = _exam(client)
    client.post(f"/api/exams/{exam_id}/questions/bulk", json={"questions": [
        {"number": n, "parent_number": p, "max_marks": m} for n, p, m in PARTS[:2]]})
    r = client.post(f"/api/exams/{exam_id}/marking-scheme",
                    files={"file": ("scheme.pdf", _text_pdf(SCHEME), "application/pdf")})
    assert r.status_code == 200 and r.json()["has_text"]
    d = client.post(f"/api/exams/{exam_id}/marking-scheme/extract").json()
    assert d["method"] == "heuristic"
    by = {x["number"]: x for x in d["rubrics"]}
    assert [c["max_marks"] for c in by["1a"]["criteria"]] == [0.5, 1, 0.5, 0.5, 0.5]
    assert not by["1a"]["problems"]
    assert "class, attributes, operations" in by["1b"]["criteria"][1]["description"]
    assert by["1b"]["problems"] == ["Criteria add up to 2.5; the part is worth 2."]  # copied, not rescaled
    r = client.post(f"/api/exams/{exam_id}/rubrics/bulk", json={
        "rubrics": [{"question_id": by["1a"]["question_id"], "criteria": by["1a"]["criteria"]}],
        "append_instructions": "Accept equivalent answers."}).json()
    assert r["saved"] == 1
    exam = client.get(f"/api/exams/{exam_id}").json()
    q1a = next(q for q in exam["questions"] if q["number"] == "1a")
    assert [c["key"] for c in q1a["criteria"]] == ["C1", "C2", "C3", "C4", "C5"]
    assert not exam["validation"]["questions"][q1a["id"]]["errors"]
    assert exam["instructions"].endswith("Accept equivalent answers.")


def test_scanned_scheme_in_demo_mode_says_it_needs_the_model(client):
    _register(client)
    exam_id = _exam(client)
    client.post(f"/api/exams/{exam_id}/questions", json={"number": "1", "max_marks": 5})
    client.post(f"/api/exams/{exam_id}/marking-scheme", files={"file": ("sheet.jpg", _jpeg(), "image/jpeg")})
    d = client.post(f"/api/exams/{exam_id}/marking-scheme/extract").json()
    assert d["method"] == "none" and "demo mode" in d["note"] and not d["rubrics"]


def test_model_reads_a_scanned_scheme(client, scripted):
    _register(client)
    exam_id = _exam(client)
    client.post(f"/api/exams/{exam_id}/questions/bulk", json={"questions": [
        {"number": n, "parent_number": p, "max_marks": m} for n, p, m in PARTS[-1:]]})
    seen = {}

    def handler(req):
        seen["images"] = sum(1 for p in req.parts if p.type == "image")
        seen["text"] = "\n".join(p.text or "" for p in req.parts if p.type == "text")
        return {"rubrics": [{"question_number": "6(b)", "criteria": [
            {"title": "MTTF", "max_marks": 1, "description": "10000 / 5 = 2000 hrs",
             "partial_rules": [{"condition": "Right formula, wrong answer", "marks": 0.5}], "alternatives": ""},
            {"title": "Failure rate", "max_marks": 1, "description": "1 / MTTF = 0.0005 per hr",
             "partial_rules": [{"condition": "nonsense rule", "marks": 1}], "alternatives": ""}]},
            {"question_number": "9z", "criteria": []}],
            "general_notes": ["Accept equivalent answers."], "unreadable": []}

    scripted({"parse_marking_scheme": handler})
    client.post(f"/api/exams/{exam_id}/marking-scheme", files={"file": ("sheet.jpg", _jpeg(), "image/jpeg")})
    d = client.post(f"/api/exams/{exam_id}/marking-scheme/extract").json()
    assert d["method"] == "model" and seen["images"] == 1
    assert "6b (2 marks)" in seen["text"]
    (r,) = d["rubrics"]
    assert r["number"] == "6b" and r["criteria_total"] == 2 and not r["problems"]
    assert r["criteria"][1]["partial_rules"] == []  # a "partial" worth the full mark is dropped
    assert d["unmatched"] == ["9z"] and d["general_notes"] == ["Accept equivalent answers."]


# ---------------------------------------------------------------- schema upgrade


def test_missing_nullable_columns_are_added_to_an_old_database():
    eng = get_engine()
    with eng.begin() as conn:
        conn.exec_driver_sql('ALTER TABLE "questions" DROP COLUMN "choice_group"')
    assert "choice_group" not in {c["name"] for c in inspect(eng).get_columns("questions")}
    _add_missing_columns(eng)
    assert "choice_group" in {c["name"] for c in inspect(eng).get_columns("questions")}


# ---------------------------------------------------------------- helpers


def _register(client):
    r = client.post("/api/auth/register", json={"name": "Prof", "email": "prof@uni.edu", "password": "correct-horse-1"})
    assert r.status_code == 200, r.text


def _exam(client) -> str:
    r = client.post("/api/exams", json={"name": "SE II Mid", "max_marks": 20, "mark_step": 0.5})
    return r.json()["id"]


def test_norm_accepts_printed_part_labels():
    assert {scheme.norm(x) for x in ["1(a)", "Q1a", "1 a", "1.a", "1a"]} == {"1a"}


def test_two_photos_become_one_two_page_document(client):
    _register(client)
    exam_id = _exam(client)
    r = client.post(f"/api/exams/{exam_id}/marking-scheme",
                    files=[("file", ("p1.jpg", _jpeg(), "image/jpeg")), ("file", ("p2.png", _png(), "image/png"))])
    assert r.status_code == 200, r.text
    assert r.json()["pages"] == 2


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (200, 300), "white").save(buf, "PNG")
    return buf.getvalue()


def _stored_files(kind: str) -> list[tuple[bool, bool]]:
    """(row marked deleted, bytes still on disk) for each stored file of a kind."""
    from app.db import SessionLocal
    from app.models import StoredFile
    from app.storage import _path_for

    with SessionLocal() as s:
        return [(f.deleted_at is not None, _path_for(f.storage_key).exists())
                for f in s.query(StoredFile).filter(StoredFile.kind == kind)]


def test_replacing_or_deleting_the_paper_and_scheme_removes_their_files(client):
    _register(client)
    exam_id = _exam(client)
    for kind, url in (("question_paper", "question-paper"), ("marking_scheme", "marking-scheme")):
        client.post(f"/api/exams/{exam_id}/{url}", files={"file": ("a.jpg", _jpeg(), "image/jpeg")})
        client.post(f"/api/exams/{exam_id}/{url}", files={"file": ("b.jpg", _jpeg(310, 200), "image/jpeg")})
        assert sorted(_stored_files(kind)) == [(False, True), (True, False)]  # the replaced copy is gone
    assert client.delete(f"/api/exams/{exam_id}").status_code == 200
    for kind in ("question_paper", "marking_scheme"):
        assert _stored_files(kind) == [(True, False), (True, False)]
