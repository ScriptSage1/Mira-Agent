"""Local, disposable rehearsal with synthetic Data Structures papers."""
import os, sys, tempfile
import logging
from pathlib import Path

backend = Path.cwd()
assert (backend / "app/demo/sample_docs.py").exists(), "Start from paperEVAL/backend"
sys.path.insert(0, str(backend))
with tempfile.TemporaryDirectory(prefix="mira-rehearsal-", ignore_cleanup_errors=True) as folder:
    os.environ.update(MIRA_DATA_DIR=folder, DATABASE_URL="", MODEL_PROVIDER="mock",
                      WORKER_ENABLED="false", OCR_ENGINE="none")
    from fastapi.testclient import TestClient
    from app.main import app
    from app.demo import sample_docs as sd
    ORDER = ["1", "2a", "2b", "3", "4"]
    from app.jobs.worker import drain
    import uvicorn

    logging.getLogger("httpx2").setLevel(logging.WARNING)
    with TestClient(app, headers={"X-Requested-With": "MiraAgent"}) as client:
        client.post("/api/auth/register", json={"name": "Dr. Priya Raman", "email": "prof@uni.edu",
                                                  "password": "correct-horse-1"}).raise_for_status()
        exam = client.post("/api/exams", json={
            "name": "CS201 DS", "subject": "Data Structures", "course": "B.Tech CSE",
            "max_marks": 20, "mark_step": 0.5, "exam_date": "2026-11-20",
        }).raise_for_status().json()["id"]
        url = f"/api/exams/{exam}"
        client.post(url + "/question-paper", files={
            "file": ("CS201.pdf", sd.question_paper_pdf(), "application/pdf")
        }).raise_for_status()
        questions = client.post(url + "/question-paper/extract").raise_for_status().json()["questions"]
        for q in questions:
            if q["number"] == "2":
                q["max_marks"] = 6
        client.post(url + "/questions/bulk", json={"questions": questions}).raise_for_status()
        ids = {q["number"]: q["id"] for q in client.get(url).json()["questions"]}
        for number, criteria in sd.RUBRIC.items():
            client.put(url + f"/questions/{ids[number]}/rubric",
                       json={"criteria": criteria, "penalties": []}).raise_for_status()
        csv = "roll_number,name,email,password\n" + "\n".join(
            f"{roll},{name},{email},student-pass-{i}" for i, (roll, name, email) in enumerate(sd.STUDENTS))
        client.post(url + "/students/import", files={"file": ("roster.csv", csv.encode(), "text/csv")}).raise_for_status()
        papers = []
        for (roll, name, _), answers in zip(sd.STUDENTS, [sd.STRONG, sd.WEAK, sd.STRONG]):
            pdf = sd.typed_script(roll, name, answers, ORDER)
            papers.append(("files", (roll + ".pdf", pdf, "application/pdf")))
        response = client.post(url + "/submissions", files=papers)
        if not all(row["ok"] for row in response.raise_for_status().json()["results"]):
            raise RuntimeError("Could not upload the rehearsal scripts.")
        scripts = client.get(url + "/submissions").json()
        sample = next(s["id"] for s in scripts if s["original_filename"] == "22CS003.pdf")
        client.post(url + "/evaluate", json={"submission_ids": [sample], "calibration": True}).raise_for_status()
        client.post(url + "/evaluate", json={}).raise_for_status()
        drain()
        ready = client.get(url + "/submissions").json()
        if len(ready) != 3 or any(s["status"] != "needs_review" for s in ready):
            raise RuntimeError("Demo preparation failed. Check the sample data.")
    from app.config import settings
    settings.worker_enabled = True
    print("Offline keyword demo | http://127.0.0.1:8141 | Ctrl+C to stop. Each launch starts fresh.")
    print("See DEMO.md for the local rehearsal logins.")
    try:
        uvicorn.run(app, host="127.0.0.1", port=8141)
    finally:
        from app.db import get_engine
        get_engine().dispose()
