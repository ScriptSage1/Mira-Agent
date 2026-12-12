<p align="center">
  <img src="frontend/public/brand/mira-head-256.png" alt="Mira, the Mira Agent mascot" width="128">
  <br>
  <img src="frontend/public/brand/mira-wordmark-120.png" alt="Mira Agent" height="48">
</p>

# Mira Agent

AI-assisted answer-sheet evaluation with evidence you can check.

Teachers set up an examination, write a rubric for every question, and upload scanned or digital answer scripts.
Each script is checked (readable? rotated? blank pages? text layer or scan?), answers are matched to questions, and
every answer is evaluated **only against the teacher's rubric**. Each criterion gets a status, marks, a reason and the
exact location of the evidence on the page. The teacher reviews everything in a three-panel workspace, overrides
anything (the AI's values are kept separately and every change is audited), approves, and publishes. Students then
see their own annotated script: green boxes for criteria met, amber for partial credit.

- Scores are always computed by the application from validated criterion marks, never taken from the model.
- The model never writes coordinates. It cites numbered text regions that the application found on the page, so boxes
  can only land where text was actually found, and quotes are checked against those regions.
- Invalid model output is repaired or rejected. A question that cannot be evaluated is shown as **not evaluated**
  for manual grading; failures are never shown as completed.
- **Demo mode** (`MODEL_PROVIDER=mock`, the default without configuration) uses a keyword heuristic. It is labelled
  "DEMO" on every screen and every mark, is always flagged for review, and cannot read scans.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and [docs/CONFIGURATION.md](docs/CONFIGURATION.md)
for every setting.

## Requirements

- Python 3.12+ (developed on 3.14)
- Node.js 20+ (to build the frontend)
- For real evaluation: Anthropic API access (`ant auth login`, or `ANTHROPIC_API_KEY` on servers)
- Optional: `tesseract` on PATH if you choose `OCR_ENGINE=tesseract`

## Run locally

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
cd frontend
npm install
npm run build
```

Demo data: a Software Engineering examination (45 marks, nine questions with rubrics) and one real handwritten answer sheet, read from `backend/app/demo/files/se_answer_sheet.pdf`. That file is not in the repository (real answer sheets are never committed): put any scanned answer sheet PDF there before running `seed-demo`, or upload one later on the Scripts tab as `SE24001_<anything>.pdf`. Without it the exam, rubrics and accounts are still created. The original sheet came without a question paper, so the questions are reconstructed from its answers; the generated question paper says so. In demo mode the sheet stops at **Needs attention**, because the demo provider cannot read handwriting. With a real model (below) it is read and evaluated.

```powershell
cd backend
.\.venv\Scripts\python -m app.cli seed-demo
```

Start the server (API, background workers and the built frontend on one port):

```powershell
cd backend
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Open http://localhost:8000. Demo sign-ins created by `seed-demo`:

- Teacher: `teacher@demo.mira-agent.local` / `teach-demo-1`
- Student: `student@demo.mira-agent.local` / `student-demo-1` (linked to the demo answer sheet)

These accounts exist only in your local database. Do not seed demo data on a production server.

### Real AI evaluation

```powershell
ant auth login   # or set ANTHROPIC_API_KEY
$env:MODEL_PROVIDER = "anthropic"
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

The default model is `claude-opus-5-5` (`MODEL_NAME`).

To use the Claude Code CLI and its sign-in instead of the API (Sonnet at high effort by default):

```powershell
$env:MODEL_PROVIDER = "claude_cli"
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

See [docs/CONFIGURATION.md](docs/CONFIGURATION.md#claude-code-cli-as-the-backend) for how the calls are locked down.

Start with a calibration sample (Scripts tab → select a few →
*Evaluate as calibration sample*, then enter your own marks on the Calibration tab) before evaluating the whole batch.

### Frontend development

```powershell
cd frontend
npm run dev
```

Vite serves the UI on http://localhost:5173 and proxies `/api` to the backend on port 8000.

## Tests

```powershell
cd backend
.\.venv\Scripts\python -m pytest
```

70 tests cover: coordinate conversion for every page rotation; corrupted, encrypted, blank, rotated, skewed,
low-contrast and handwritten-style scans (region detection checked against ground truth); equations and diagrams;
answer identification (out of order, continuations, skipped answers, sub-questions); the evaluation harness (schema
violations, invented criteria, marks off the step, partial-credit rules, invalid evidence, prompt injection,
refusals, consistency checks); annotation alignment (rendered box pixels around the cited text, upright and rotated);
the job queue (retries, back-off, failure visibility, manual retry, de-duplication, crashed-worker leases, no
duplicate evaluations); rubric validation and change detection; and the full HTTP workflow from registration to the
student portal, including access control between teachers and between students.

Tests use a scripted stand-in for the model. No test calls the real API.

## Deploying

A single server is enough for one department:

1. Build the frontend (`npm run build`); the API serves `frontend/dist`.
2. Run `uvicorn app.main:app --host 127.0.0.1 --port 8000` under a process manager (systemd, NSSM on Windows) behind
   a reverse proxy that terminates HTTPS (nginx, Caddy, IIS). Set `COOKIE_SECURE=true`.
3. Put `MIRA_DATA_DIR` on encrypted, backed-up storage readable only by the service account. Files are never
   exposed by URL; every download goes through an authorisation check.
4. Provide `ANTHROPIC_API_KEY` through the service's environment or secret store, not a file in the repository.
5. Set `ALLOW_TEACHER_SIGNUP=false` and create staff accounts with
   `python -m app.cli create-user --email … --name … --role teacher` (prompts for the password).
6. Schedule `python -m app.cli purge-expired` daily to apply retention periods.
7. For more throughput run extra workers (`WORKER_ENABLED=false` on the API, `python -m app.cli worker` elsewhere) and
   move to PostgreSQL via `DATABASE_URL`. SQLite (WAL) is fine for one API process with in-process workers.

## Licensing note

PDF handling uses PyMuPDF, which is AGPL-3.0 (commercial licences are available from Artifex). If you distribute
this software or offer it as a network service to others, comply with the AGPL or obtain a commercial licence, or
replace PyMuPDF (it is confined to `app/pipeline/` and `app/services/qpaper.py`).

## Known limitations

- The real model path (Anthropic provider) is implemented and unit-tested against a scripted stand-in, but has not
  been exercised against the live API in this repository's test runs.
- Handwriting OCR quality depends on the vision model; illegible regions are flagged, not guessed.
- Teachers can move answer regions between questions but cannot yet draw new evidence boxes by hand.
- Identity details in page headers are hidden from the model; names written inside answers are not detected.
