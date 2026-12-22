"""End-to-end workflow through the HTTP API (teacher â†’ student)."""
from __future__ import annotations

import io
import zipfile

from app.demo import sample_docs as sd
from app.jobs.worker import drain
from tests.conftest import keyword_evaluator

ORDER = ["1", "2a", "2b", "3", "4"]


def register_teacher(client, email="prof@uni.edu"):
    r = client.post("/api/auth/register", json={"name": "Prof", "email": email, "password": "correct-horse-1"})
    assert r.status_code == 200, r.text
    return r.json()["user"]


def setup_exam(client) -> str:
    r = client.post("/api/exams", json={"name": "CS201 DS", "subject": "Data Structures", "max_marks": 20,
                                        "mark_step": 0.5, "exam_date": "2026-11-20"})
    assert r.status_code == 200, r.text
    exam_id = r.json()["id"]
    # question paper â†’ draft questions (not authoritative) â†’ teacher saves them
    r = client.post(f"/api/exams/{exam_id}/question-paper",
                    files={"file": ("qp.pdf", sd.question_paper_pdf(), "application/pdf")})
    assert r.status_code == 200 and r.json()["has_text"]
    drafts = client.post(f"/api/exams/{exam_id}/question-paper/extract").json()
    nums = [q["number"] for q in drafts["questions"]]
    assert nums == ["1", "2", "2a", "2b", "3", "4"], nums
    assert drafts["method"] == "heuristic"
    by_num = {q["number"]: q for q in drafts["questions"]}
    assert by_num["2a"]["parent_number"] == "2" and by_num["1"]["max_marks"] == 5
    by_num["2"]["max_marks"] = 6
    r = client.post(f"/api/exams/{exam_id}/questions/bulk", json={"questions": list(by_num.values())})
    assert r.json()["created"] == 6
    exam = client.get(f"/api/exams/{exam_id}").json()
    assert not exam["validation"]["ready"]  # no rubrics yet
    qid = {q["number"]: q["id"] for q in exam["questions"]}
    # invalid rubric: criteria exceed the question's maximum
    bad = client.put(f"/api/exams/{exam_id}/questions/{qid['1']}/rubric",
                     json={"criteria": [{"title": "Too big", "max_marks": 9, "description": "x"}]}).json()
    assert any("more than the question's maximum" in e for e in bad["validation"]["errors"])
    for num, crits in sd.RUBRIC.items():
        r = client.put(f"/api/exams/{exam_id}/questions/{qid[num]}/rubric", json={"criteria": crits, "penalties": []})
        assert r.status_code == 200 and not r.json()["validation"]["errors"], r.json()
    assert client.get(f"/api/exams/{exam_id}").json()["validation"]["ready"]
    # roster with student accounts
    csv_text = "roll_number,name,email,password\n" + "\n".join(
        f"{roll},{name},{email},student-pass-{i}" for i, (roll, name, email) in enumerate(sd.STUDENTS))
    r = client.post(f"/api/exams/{exam_id}/students/import", files={"file": ("r.csv", csv_text, "text/csv")})
    assert r.json()["enrolled"] == 8 and r.json()["accounts_created"] == 8
    return exam_id


def upload_scripts(client, exam_id):
    files = [
        ("files", ("22CS001_answers.pdf", sd.typed_script("22CS001", "Aarav", sd.STRONG, ORDER), "application/pdf")),
        ("files", ("22CS002.pdf", sd.typed_script("22CS002", "Bianca", sd.WEAK, ORDER), "application/pdf")),
        ("files", ("broken.pdf", sd.corrupted_pdf(), "application/pdf")),
        ("files", ("notes.txt", b"hello", "text/plain")),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("batch/22CS003.pdf", sd.typed_script("22CS003", "Chen", sd.STRONG, ["3", "1", "4", "2a", "2b"]))
        zf.writestr("batch/unknown_student.pdf", sd.typed_script("99XX999", "Nobody", sd.WEAK, ORDER))
    files.append(("files", ("bulk.zip", buf.getvalue(), "application/zip")))
    r = client.post(f"/api/exams/{exam_id}/submissions", files=files)
    assert r.status_code == 200, r.text
    res = {x["filename"]: x for x in r.json()["results"]}
    assert res["22CS001_answers.pdf"]["ok"] and res["22CS001_answers.pdf"]["student_roll"] == "22CS001"
    assert res["22CS003.pdf"]["ok"] and res["22CS003.pdf"]["student_roll"] == "22CS003"
    assert not res["broken.pdf"]["ok"] and not res["notes.txt"]["ok"]
    assert res["unknown_student.pdf"]["ok"] and res["unknown_student.pdf"]["student_roll"] is None
    # same file again is rejected as a duplicate
    again = client.post(f"/api/exams/{exam_id}/submissions", files=[files[0]]).json()["results"][0]
    assert not again["ok"] and "Duplicate" in again["message"]
    return {s["original_filename"]: s for s in client.get(f"/api/exams/{exam_id}/submissions").json()}


def review_flags(client, sid):
    questions = client.get(f"/api/submissions/{sid}/evaluation").json()["questions"]
    for q in questions:
        if q["requires_review"] or q["is_mock"] or q["failed"]:
            assert client.patch(f"/api/question-evaluations/{q['id']}", json={"reviewed": True}).status_code == 200


def test_scan_preview_warns_on_image_only_files(client):
    register_teacher(client)
    exam = setup_exam(client)
    image, _ = sd.scanned_script("22CS001", "Aarav", sd.STRONG, ORDER)
    result = client.post(f"/api/exams/{exam}/submissions",
                         files={"files": ("22CS001.pdf", image, "application/pdf")}).json()["results"][0]
    assert result["ok"] and any(f["code"] == "scan_preview" for f in result["flags"])


def test_offline_review_guards(client):
    register_teacher(client)
    exam = setup_exam(client)
    sid = upload_scripts(client, exam)["22CS001_answers.pdf"]["id"]
    client.post(f"/api/exams/{exam}/evaluate", json={"submission_ids": [sid]})
    drain()
    assert client.post(f"/api/submissions/{sid}/approve").status_code == 409
    bulk = client.post(f"/api/exams/{exam}/approve", json={"submission_ids": [sid]}).json()
    assert bulk["approved"] == 0 and bulk["errors"]
    assert all(not q["reviewed"] for q in client.get(f"/api/submissions/{sid}/evaluation").json()["questions"])
    review_flags(client, sid)
    assert client.post(f"/api/submissions/{sid}/approve").status_code == 200
    assert client.post(f"/api/exams/{exam}/publish", json={}).json()["published"] == 1
    assert client.get("/api/dashboard/activity").json()[0]["exam_id"] == exam
    client.post("/api/auth/logout")
    register_teacher(client, "other@example.edu")
    assert client.get("/api/dashboard/activity").json() == []
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": sd.STUDENTS[0][2], "password": "student-pass-0"})
    result = client.get("/api/student/results").json()[0]
    detail = client.get(f"/api/student/results/{result['id']}")
    assert detail.status_code == 200 and "[DEMO:" not in detail.text


def test_full_workflow(client, scripted):
    scripted({"evaluate_question": keyword_evaluator({"C1": ("LIFO", "satisfied"), "C2": ("FIFO", "partial"),
                                                      "C3": ("printer", "satisfied")}),
              # identification falls back to the label detector when the model doesn't answer
              })
    register_teacher(client)
    exam_id = setup_exam(client)
    subs = upload_scripts(client, exam_id)
    assert len(subs) == 4

    # calibration on a sample first
    sample = subs["22CS001_answers.pdf"]["id"]
    r = client.post(f"/api/exams/{exam_id}/evaluate", json={"submission_ids": [sample], "calibration": True})
    assert r.json()["queued"] == 1 and not r.json()["demo_mode"]
    # the same script cannot be queued twice while active
    assert client.post(f"/api/exams/{exam_id}/evaluate", json={"submission_ids": [sample]}).json()["queued"] == 0
    drain()
    ev = client.get(f"/api/submissions/{sample}/evaluation").json()
    assert ev["submission"]["status"] in ("evaluated", "needs_review")
    q1 = next(q for q in ev["questions"] if q["question_number"] == "1")
    c1 = next(c for c in q1["criteria"] if c["key"] == "C1")
    assert c1["ai"]["status"] == "satisfied" and c1["evidence"] and c1["evidence"][0]["verified"]
    # partial rule from the teacher's rubric was applied with its exact marks
    c2 = next(c for c in q1["criteria"] if c["key"] == "C2")
    assert c2["ai"]["status"] == "partial" and c2["ai"]["marks"] == 1
    assert q1["ai_score"] == 1.5 + 1 + 2

    # blind calibration marks and report
    marks = {c["criterion_id"]: c["ai"]["marks"] for q in ev["questions"] for c in q["criteria"]}
    first = next(iter(marks))
    marks[first] = 0
    assert client.put(f"/api/submissions/{sample}/blind-marks", json={"marks": marks}).status_code == 200
    rep = client.get(f"/api/exams/{exam_id}/calibration").json()
    assert rep["blind"]["overall"]["n"] == len(marks)
    assert rep["blind"]["largest_disagreements"][0]["teacher"] == 0

    # full batch
    r = client.post(f"/api/exams/{exam_id}/evaluate", json={})
    assert r.json()["queued"] == 3
    drain()
    subs = {s["original_filename"]: s for s in client.get(f"/api/exams/{exam_id}/submissions").json()}
    assert all(s["status"] in ("evaluated", "needs_review") for s in subs.values()), subs
    ooo = client.get(f"/api/submissions/{subs['22CS003.pdf']['id']}/evaluation").json()
    assert {q["question_number"] for q in ooo["questions"]} == {"1", "2a", "2b", "3", "4"}

    # teacher override: AI value preserved, final changes, total recomputed, history recorded
    before_total = ev["submission"]["total_final"]
    r = client.patch(f"/api/criterion-evaluations/{c2['id']}",
                     json={"marks": 1.5, "final_reason": "Fully explained.", "teacher_comment": "internal note",
                           "override_reason": "AI too strict"})
    assert r.status_code == 200, r.text
    assert r.json()["total_final"] == before_total + 0.5
    ev2 = client.get(f"/api/submissions/{sample}/evaluation").json()
    c2b = next(c for q in ev2["questions"] for c in q["criteria"] if c["id"] == c2["id"])
    assert c2b["ai"]["marks"] == 1 and c2b["final"]["marks"] == 1.5 and c2b["final"]["status"] == "satisfied"
    assert c2b["overridden"]
    hist = client.get(f"/api/submissions/{sample}/history").json()
    assert any(h["field"] == "marks" and h["old"] == 1 and h["new"] == 1.5 and h["user"] == "Prof" for h in hist)
    # invalid overrides rejected
    assert client.patch(f"/api/criterion-evaluations/{c2['id']}", json={"marks": 1.3}).status_code == 422
    assert client.patch(f"/api/criterion-evaluations/{c2['id']}", json={"marks": 9}).status_code == 422

    # approve + publish
    for name in ("22CS001_answers.pdf", "22CS002.pdf", "unknown_student.pdf"):
        review_flags(client, subs[name]["id"])
        assert client.post(f"/api/submissions/{subs[name]['id']}/approve").status_code == 200
    # approved scripts are locked
    assert client.patch(f"/api/criterion-evaluations/{c2['id']}", json={"marks": 1}).status_code == 409
    drain()  # final annotated copies
    pub = client.post(f"/api/exams/{exam_id}/publish", json={}).json()
    assert pub["published"] == 2, pub
    assert pub["skipped"][0]["reason"] == "no student linked to this script"

    import csv
    summary = client.get(f"/api/submissions/{sample}/marks").json()
    assert sum(m["score"] for m in summary if m["counted"]) == before_total + 0.5
    export = client.get(f"/api/exams/{exam_id}/marks.csv")
    rows = list(csv.DictReader(export.content.decode("utf-8-sig").splitlines()))
    assert [r["Roll number"] for r in rows] == ["22CS001", "22CS002"]
    assert float(rows[0]["Total"]) == before_total + 0.5
    assert "Counted questions" not in rows[0] and "Maximum" not in rows[0]
    assert list(rows[0])[-1] == "Total" and None not in rows[0]
    for m in summary:
        value = rows[0]["Q" + m["number"]]
        assert (float(value) == m["score"]) if m["counted"] else (value == "N/A")

    # ---------------- student portal
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": "aarav@student.example.edu",
                                                "password": "student-pass-0"}).status_code == 200
    results = client.get("/api/student/results").json()
    assert len(results) == 1 and results[0]["total"] == before_total + 0.5
    rid = results[0]["id"]
    detail = client.get(f"/api/student/results/{rid}").json()
    flat = str(detail)
    assert "internal note" not in flat and "ai_" not in flat and "review" not in flat.lower()
    assert detail["annotations"] and all(a["color"] in ("#1a8c45", "#d98505") for a in detail["annotations"])
    assert client.get(f"/api/student/results/{rid}/pages/0.png").headers["content-type"] == "image/png"
    pdf = client.get(f"/api/student/results/{rid}/annotated.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(f"/api/exams/{exam_id}/marks.csv").status_code == 403
    assert client.get(f"/api/submissions/{sample}/marks").status_code == 403
    # teacher endpoints and other students' data are off-limits
    assert client.get(f"/api/exams/{exam_id}").status_code == 403
    assert client.get(f"/api/submissions/{sample}/original.pdf").status_code == 403
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "chen@student.example.edu", "password": "student-pass-2"})
    assert client.get("/api/student/results").json() == []  # Chen's script is not published
    assert client.get(f"/api/student/results/{rid}").status_code == 404
    assert client.get(f"/api/student/results/{rid}/annotated.pdf").status_code == 404


def test_auth_and_exam_isolation(client):
    register_teacher(client, "a@uni.edu")
    exam_id = client.post("/api/exams", json={"name": "Mine", "max_marks": 10}).json()["id"]
    client.post("/api/auth/logout")
    assert client.get("/api/exams").status_code == 401
    register_teacher(client, "b@uni.edu")
    assert client.get(f"/api/exams/{exam_id}").status_code == 404  # another teacher's exam is invisible
    assert client.get("/api/exams").json() == []
    # CSRF: state-changing request without the header is refused
    from fastapi.testclient import TestClient

    raw = TestClient(client.app, cookies=client.cookies)
    assert raw.post("/api/exams", json={"name": "x", "max_marks": 1}).status_code == 403
    assert client.post("/api/auth/login", json={"email": "b@uni.edu", "password": "wrong-password"}).status_code == 401


def test_teacher_and_student_signed_in_together(client):
    register_teacher(client)
    exam_id = setup_exam(client)
    assert client.post("/api/auth/login", json={"email": sd.STUDENTS[0][2],
                                                "password": "student-pass-0"}).status_code == 200
    as_teacher, as_student = {"X-Session-Role": "teacher"}, {"X-Session-Role": "student"}
    assert client.get("/api/auth/me", headers=as_teacher).json()["user"]["role"] == "teacher"
    assert client.get("/api/auth/me", headers=as_student).json()["user"]["role"] == "student"
    # No header here: images and PDF links can't send one.
    assert client.get(f"/api/exams/{exam_id}").status_code == 200
    assert client.get("/api/student/results").status_code == 200
    # Signing out of one side leaves the other signed in, and the student still can't reach teacher data.
    client.post("/api/auth/logout", headers=as_teacher)
    assert client.get("/api/auth/me", headers=as_teacher).status_code == 401
    assert client.get("/api/auth/me", headers=as_student).status_code == 200
    assert client.get(f"/api/exams/{exam_id}").status_code == 403


def test_rubric_change_marks_evaluations_stale_and_reevaluates_selectively(client, scripted):
    prov = scripted({"evaluate_question": keyword_evaluator()})
    register_teacher(client)
    exam_id = setup_exam(client)
    client.post(f"/api/exams/{exam_id}/submissions", files=[("files", ("22CS001.pdf", sd.typed_script(
        "22CS001", "A", sd.STRONG, ORDER), "application/pdf"))])
    client.post(f"/api/exams/{exam_id}/evaluate", json={})
    drain()
    sid = client.get(f"/api/exams/{exam_id}/submissions").json()[0]["id"]
    exam = client.get(f"/api/exams/{exam_id}").json()
    assert exam["stale_evaluations"] == 0
    q4 = next(q for q in exam["questions"] if q["number"] == "4")
    crits = q4["criteria"]
    crits[0]["max_marks"] = 1.5
    crits[1]["max_marks"] = 2.5
    client.put(f"/api/exams/{exam_id}/questions/{q4['id']}/rubric", json={"criteria": crits, "penalties": []})
    exam = client.get(f"/api/exams/{exam_id}").json()
    assert exam["stale_evaluations"] == 1 and exam["stale_scripts"] == 1
    # approval is blocked while stale
    assert client.post(f"/api/submissions/{sid}/approve").status_code == 409
    calls_before = len(prov.calls)
    assert client.post(f"/api/exams/{exam_id}/reevaluate-stale").json()["scripts"] == 1
    drain()
    assert len(prov.calls) - calls_before == 1  # only question 4 was re-evaluated
    assert client.get(f"/api/exams/{exam_id}").json()["stale_evaluations"] == 0
    review_flags(client, sid)
    assert client.post(f"/api/submissions/{sid}/approve").status_code == 200


def test_manual_question_mapping_triggers_targeted_reevaluation(client, scripted):
    prov = scripted({"evaluate_question": keyword_evaluator()})
    register_teacher(client)
    exam_id = setup_exam(client)
    client.post(f"/api/exams/{exam_id}/submissions", files=[("files", ("22CS001.pdf", sd.typed_script(
        "22CS001", "A", sd.STRONG, ORDER), "application/pdf"))])
    client.post(f"/api/exams/{exam_id}/evaluate", json={})
    drain()
    sid = client.get(f"/api/exams/{exam_id}/submissions").json()[0]["id"]
    layout = client.get(f"/api/submissions/{sid}/layout").json()
    mapping = {a["question_id"]: a["segment_keys"] for a in layout["assignments"]}
    q4 = next(q for q in client.get(f"/api/exams/{exam_id}").json()["questions"] if q["number"] == "4")
    moved = mapping[q4["id"]].pop()
    n = len(prov.calls)
    r = client.put(f"/api/submissions/{sid}/assignments", json={"assignments": mapping})
    assert r.json()["changed"] == 1
    drain()
    assert len(prov.calls) == n + 1
    layout2 = client.get(f"/api/submissions/{sid}/layout").json()
    assert moved not in next(a for a in layout2["assignments"] if a["question_id"] == q4["id"])["segment_keys"]
