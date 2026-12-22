<p align="center">
  <img src="docs/readme/banner.svg" width="880" alt="Mira-Agent, in pixel art: the Mira mascot and wordmark next to an answer sheet where green and amber evidence boxes appear one by one, each with a short note and the marks beside it">
</p>

<p align="center">
  AI-assisted answer-sheet marking that <b>follows your rubric</b> and <b>shows its evidence on the page</b>.<br>
  Teachers stay in charge: every mark can be checked, changed and approved before a student sees it.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-1fbdb5?style=flat-square&labelColor=3a1233" alt="Python 3.12 or newer">
  <img src="https://img.shields.io/badge/FastAPI-backend-1fbdb5?style=flat-square&labelColor=3a1233" alt="FastAPI backend">
  <img src="https://img.shields.io/badge/React_19-TypeScript-1fbdb5?style=flat-square&labelColor=3a1233" alt="React 19 and TypeScript">
  <img src="https://img.shields.io/badge/Claude-Opus_%7C_Sonnet-fdc254?style=flat-square&labelColor=3a1233" alt="Evaluates with Claude Opus or Sonnet">
  <img src="https://img.shields.io/badge/tests-90_passing-fdc254?style=flat-square&labelColor=3a1233" alt="90 tests passing">
</p>

<p align="center">
  <a href="#demo-logins">Demo logins</a>
  <a href="#quick-start"><img src="https://img.shields.io/badge/Quick-start-1fbdb5?style=for-the-badge&labelColor=3a1233" alt="Quick start"></a>
  <a href="docs/ARCHITECTURE.md"><img src="https://img.shields.io/badge/How_it-works-fdc254?style=for-the-badge&labelColor=3a1233" alt="How it works"></a>
  <a href="docs/CONFIGURATION.md"><img src="https://img.shields.io/badge/All-settings-fdc254?style=for-the-badge&labelColor=3a1233" alt="All settings"></a>
</p>

<p align="center"><img src="docs/readme/divider.svg" width="880" alt=""></p>

<details>
<summary><b>Contents</b></summary>

- [What it does](#what-it-does)
- [How a script is marked](#how-a-script-is-marked)
- [Quick start](#quick-start)
- [Real AI evaluation](#real-ai-evaluation)
- [Tests](#tests)
- [Deploying](#deploying)
- [Where things are](#where-things-are)
- [Licensing note](#licensing-note)
- [Known limitations](#known-limitations)

</details>

## What it does

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/readme/icon-evidence.svg" width="40" align="left" alt="">
      <b>Evidence on the page.</b><br>
      Thick boxes mark where each criterion was met (green), partly met (amber) or needs a look (blue-grey), with a short note beside every box.
    </td>
    <td width="50%" valign="top">
      <img src="docs/readme/icon-rubric.svg" width="40" align="left" alt="">
      <b>Your rubric, nothing else.</b><br>
      Each answer is marked only against the teacher's criteria and partial-credit rules. Totals are computed by the app, never taken from the model.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <img src="docs/readme/icon-approve.svg" width="40" align="left" alt="">
      <b>The teacher decides.</b><br>
      Review, adjust any mark (the AI's value is kept and every change is audited), approve, then publish.
    </td>
    <td valign="top">
      <img src="docs/readme/icon-handwriting.svg" width="40" align="left" alt="">
      <b>Reads handwriting.</b><br>
      Scans are checked for rotation, skew, blank pages and legibility. Unreadable writing is flagged, never guessed.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <img src="docs/readme/icon-private.svg" width="40" align="left" alt="">
      <b>Private by design.</b><br>
      Files are served only through authorised routes, names and IDs are kept out of grading, and each student sees only their own script.
    </td>
    <td valign="top">
      <img src="docs/readme/icon-claude.svg" width="40" align="left" alt="">
      <b>Runs on Claude.</b><br>
      Claude Opus through the API, or Sonnet at medium effort through your Claude Code sign-in. A clearly labelled demo mode needs neither.
    </td>
  </tr>
</table>

## How a script is marked

```mermaid
flowchart LR
  A[Upload scripts] --> B[Check pages]
  B --> C[Read text and handwriting]
  C --> D[Match answers to questions]
  D --> E[Mark against the rubric]
  E --> F[Teacher review]
  F --> G[Publish to students]
  classDef step fill:#3a1233,stroke:#1fbdb5,stroke-width:2px,color:#fbf6f1
  classDef human fill:#fdc254,stroke:#3a1233,stroke-width:2px,color:#3a1233
  class A,B,C,D,E,G step
  class F human
```

- **The model never writes coordinates.** It cites numbered text regions the app found on the page, so a box can only
  land where text really is, and every quote is checked against those regions.
- **Invalid output is repaired or rejected.** A question that can't be evaluated is shown as *not evaluated* for
  manual grading; failures are never shown as finished.
- **Demo mode** (`MODEL_PROVIDER=mock`, the default) uses a keyword heuristic. It flags marks for review and can't read scans.

<p align="center"><img src="docs/readme/divider.svg" width="880" alt=""></p>

## Quick start

**You need:** Python 3.12+ (developed on 3.14) and Node.js 20+. For real evaluation, Anthropic API access
(`ant auth login`, or `ANTHROPIC_API_KEY` on servers) a signed-in Claude Code CLI, or a local llama.cpp server. Optional: `tesseract` on PATH for
`OCR_ENGINE=tesseract`.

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

```powershell
cd backend
.\.venv\Scripts\python -m app.cli seed-demo
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Open http://localhost:8000. The server runs the API, the background workers and the built frontend on one port.

### Demo logins

**Regular app** · [localhost:8000](http://localhost:8000/login)

Run the seed command above once to create these local accounts. The student sees results only for scripts linked to that account and published by the teacher.

A teacher and a student can be signed in at once in two tabs of the same browser. Use **Student sign-in** in the top bar, or open `/login` in a new tab.

| Demo sign-in | Email | Password |
| --- | --- | --- |
| 🧑‍🏫 Teacher | `teacher@demo.mira-agent.local` | `teach-demo-1` |
| 🎓 Student | `student@demo.mira-agent.local` | `student-demo-1` |

**Offline rehearsal** · [127.0.0.1:8141](http://127.0.0.1:8141/login)

Run [Rehearse.cmd](Rehearse.cmd) on Windows after setup. Each launch creates a fresh classroom with synthetic scripts and keyword scoring. See the [rehearsal walkthrough](DEMO.md).

| Role | Email | Password |
| --- | --- | --- |
| Teacher | `prof@uni.edu` | `correct-horse-1` |
| Student | `aarav@student.example.edu` | `student-pass-0` |

Keep both sets of accounts on localhost. Never use these public passwords on a shared server. Students added separately through the roster use their own credentials.

The Windows desktop shortcut expects Claude. For direct server launches, you can set `MODEL_PROVIDER=claude_cli` in the ignored `backend/.env.local` file. Explicit environment variables take precedence.

<details>
<summary><b>About the demo data</b></summary>

`seed-demo` creates a Software Engineering examination (45 marks, nine questions with rubrics) and reads one answer
sheet from `backend/app/demo/files/se_answer_sheet.pdf`. That file is **not in the repository**: real answer sheets are
never committed. Put any scanned answer sheet PDF there before running `seed-demo`, or upload one later on the Scripts
tab as `SE24001_<anything>.pdf` so it links to the demo student. Without it, the exam, rubrics and accounts are still
created.

The questions were reconstructed from a real handwritten sheet that came without a question paper; the generated
question paper says so. In demo mode a handwritten sheet stops at **Needs attention**, because the demo provider can't
read handwriting. With a real model it is read and evaluated.

</details>

<details>
<summary><b>Frontend development</b></summary>

```powershell
cd frontend
npm run dev
```

Vite serves the UI on http://localhost:5173 and proxies `/api` to the backend on port 8000.

</details>

## Real AI evaluation

| Backend | Start with | Model |
| --- | --- | --- |
| Claude API | `ant auth login` (or set `ANTHROPIC_API_KEY`), then `$env:MODEL_PROVIDER = "anthropic"` | `claude-opus-5-5` (`MODEL_NAME`) |
| Claude Code CLI | sign in once with `claude`, then `$env:MODEL_PROVIDER = "claude_cli"` | Sonnet at medium effort (`CLAUDE_CLI_MODEL`, `CLAUDE_CLI_EFFORT`) |
| Local model (llama.cpp) | run `llama-server` with a vision model, then `$env:MODEL_PROVIDER = "llamacpp"` ([setup](docs/CONFIGURATION.md#a-local-open-source-model-llamacpp)) | whichever model the server has loaded |

```powershell
$env:MODEL_PROVIDER = "claude_cli"
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

The CLI backend uses your Claude Code sign-in, so its usage counts against that plan. Its tools are limited to reading
and web search; see [docs/CONFIGURATION.md](docs/CONFIGURATION.md#claude-code-cli-as-the-backend) for how each call is
locked down.

> [!TIP]
> Start with a calibration sample: on the Scripts tab select a few scripts → **Evaluate as calibration sample**, then
> enter your own marks on the Calibration tab before evaluating the whole batch.

<p align="center"><img src="docs/readme/divider.svg" width="880" alt=""></p>

## Tests

```powershell
cd backend
.\.venv\Scripts\python -m pytest
```

<details>
<summary><b>What the 90 tests cover</b></summary>

- Coordinate conversion for every page rotation.
- Corrupted, encrypted, blank, rotated, skewed, low-contrast, phone-photo and handwritten-style scans, with region
  detection checked against ground truth; equations and diagrams.
- Answer identification: out of order, continuations, skipped answers, sub-questions.
- The evaluation harness: schema violations, invented criteria, marks off the step, partial-credit rules, invalid
  evidence, prompt injection, refusals, consistency checks.
- Annotation alignment: rendered box pixels around the cited text, upright and rotated.
- The job queue: retries, back-off, failure visibility, manual retry, de-duplication, crashed-worker leases, no
  duplicate evaluations.
- Rubric validation and change detection.
- The Claude CLI backend: the locked-down command, tool settings, error mapping, usage limits, Windows path handling.
- The full HTTP workflow from registration to the student portal, including access control between teachers and
  between students.

Tests use a scripted stand-in for the model. No test calls the real API or the real CLI.

</details>

## Deploying

A single server is enough for one department:

1. Build the frontend (`npm run build`); the API serves `frontend/dist`.
2. Run `uvicorn app.main:app --host 127.0.0.1 --port 8000` under a process manager (systemd, NSSM on Windows) behind
   a reverse proxy that terminates HTTPS (nginx, Caddy, IIS). Set `COOKIE_SECURE=true`.
3. Put `MIRA_DATA_DIR` on encrypted, backed-up storage readable only by the service account. Files are never exposed
   by URL; every download goes through an authorisation check.
4. Provide `ANTHROPIC_API_KEY` through the service's environment or secret store, not a file in the repository.
5. Set `ALLOW_TEACHER_SIGNUP=false` and create staff accounts with
   `python -m app.cli create-user --email … --name … --role teacher` (it prompts for the password).
6. Schedule `python -m app.cli purge-expired` daily to apply retention periods.
7. For more throughput, run extra workers (`WORKER_ENABLED=false` on the API, `python -m app.cli worker` elsewhere) and
   move to PostgreSQL via `DATABASE_URL`. SQLite (WAL) is fine for one API process with in-process workers.

## Where things are

| Path | What it is |
| --- | --- |
| `backend/app/api/` | HTTP routes: auth, exams, submissions, review, student portal. |
| `backend/app/pipeline/` | Page checks, region detection, OCR, answer matching, annotated PDFs. |
| `backend/app/ai/` | The evaluation harness, prompts, JSON schemas and model providers (API, Claude CLI, demo). |
| `backend/app/jobs/` | The job queue and background workers. |
| `backend/tests/` | Backend tests. |
| `frontend/src/` | The React app: teacher workspace, review screen, student results. |
| `docs/` | [Architecture](docs/ARCHITECTURE.md), [configuration](docs/CONFIGURATION.md), and the README's pixel art (`docs/readme/`, made by `make_art.py`). |

<p align="center"><img src="docs/readme/divider.svg" width="880" alt=""></p>

## Licensing note

PDF handling uses PyMuPDF, which is AGPL-3.0 (commercial licences are available from Artifex). If you distribute this
software or offer it as a network service to others, comply with the AGPL or obtain a commercial licence, or replace
PyMuPDF (it is confined to `app/pipeline/` and `app/services/qpaper.py`).

## Known limitations

- The Claude API backend is unit-tested against a scripted stand-in but hasn't been run against the live API in this
  repository's tests. The Claude CLI backend has been run end to end on a real 15-page handwritten script.
- Handwriting quality depends on the vision model; illegible regions are flagged, not guessed.
- Teachers can move answer regions between questions but can't yet draw new evidence boxes by hand.
- Identity details in page headers are hidden from the model; names written inside answers are not detected.
