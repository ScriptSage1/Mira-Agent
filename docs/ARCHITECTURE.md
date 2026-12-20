# Mira Agent — Architecture

## 1. Repository assessment (starting point)

The repository was empty when this work started: there was no existing framework, database,
authentication, storage or model integration to preserve. Everything below was chosen
for this project. What the machine offered, and the decisions that follow from it:

| Available | Missing | Decision |
|---|---|---|
| Python 3.14, Node 24, git | Redis, Docker | Database-backed job queue (no broker). |
| PyMuPDF wheels | Tesseract OCR | Model-based OCR on deterministic layout regions; Tesseract is optional. |
| `anthropic` SDK | API key (at build time) | Provider abstraction; demo provider clearly labelled as non-AI. |

## 2. Stack

* **Backend**: FastAPI + SQLAlchemy 2 (SQLite by default; Postgres via `DATABASE_URL`).
* **PDF**: PyMuPDF (text with coordinates, rendering, drawing annotations). Note: PyMuPDF is AGPL-3.0;
  commercial deployment needs an Artifex licence or a swap of `app/pipeline/pdf_backend` users.
* **Frontend**: React + TypeScript + Vite, built to static files served by FastAPI.
* **Jobs**: `jobs` table with leases, retries, back-off, de-duplication keys, worker threads.
* **AI**: `app/ai/providers/*` behind one `ModelProvider` interface (Anthropic Claude by default).

## 3. Module map

```
backend/app/
  config.py            settings from environment variables
  db.py / models.py    ORM models (users, exams, questions, rubric, submissions, pages, segments,
                       evaluations, evidence, annotations, overrides, jobs, audit, results)
  security.py          password hashing (scrypt), DB sessions, CSRF header, role/exam guards
  storage.py           private file storage (never served statically)
  audit.py             audit-log writer
  pipeline/
    coords.py          coordinate convention + conversions (single source of truth)
    layout.py          ink-based line segmentation, deskew, rotation and quality checks for scans
    preprocess.py      Stage A: validation, text layer extraction, segments with boxes, OCR hand-off
    identify.py        Stage B: map segments to questions (heuristic + model, cross-checked)
    annotate.py        annotated-PDF generation (separate copy, original untouched)
  ai/
    providers/         anthropic_provider.py, claude_cli_provider.py, llamacpp_provider.py, mock_provider.py, base.py, registry
    prompts/           system and task prompts as text files (no prompts in business logic)
    schemas.py         JSON schemas + strict pydantic models for every model output
    harness.py         context construction, calls, validation, repair-retry, consistency checks
  services/            rubric validation/hashing/templates, scoring, uploads, question paper parsing,
                       review/overrides, calibration statistics, publication, retention
  jobs/                queue (claim/lease/retry), stage handlers, worker threads
  api/                 HTTP routers (auth, exams, questions, rubric, submissions, review,
                       calibration, jobs, student, files)
```

## 4. Coordinate convention

All stored locations are **normalised to the displayed page** (after the PDF `/Rotate`
value and any rotation correction found during preprocessing): `x, y, w, h` in `[0, 1]`,
origin at the **top-left** of the page as a reader sees it. `pipeline/coords.py` converts between
this frame, PyMuPDF's unrotated page space and rendered-image pixels. The model never produces
coordinates. It cites **segment IDs** (`p2-s14`). Those segments, and their boxes, come
from the PDF text layer or from deterministic ink segmentation of the scanned image.
Evidence boxes are always the union of real segment boxes.

## 5. Pipeline stages (each is a separately retryable job)

1. **preprocess**: open/validate PDF, page checks (blank, rotation, skew, resolution, contrast, blur),
   text layer → word/line segments; image pages → ink line segmentation → OCR (model reads the
   numbered regions, or Tesseract if installed). Problems become flags; unreadable documents stop with
   `needs_attention` instead of being evaluated.
2. **identify**: map segments to questions. A label heuristic and (when a real model is configured) a model
   pass are cross-checked; disagreements or low confidence flag the question for review.
3. **evaluate**: one model call per question with the rubric contract; strict JSON schema; application
   validation (criterion set, mark bounds, mark step, status/mark consistency, evidence IDs, excerpt
   matching); repair-retry on invalid output; scores computed by application code.
4. **annotate**: draws colour-coded boxes for satisfied/partial criteria from verified evidence into a
   copy of the PDF. Re-generated from **final** (teacher-approved) marks at approval/publication.

## 6. Trust boundaries

* AI output (`ai_*` columns) is never overwritten; teacher values live in `final_*` columns plus
  `overrides` rows and the audit log.
* Students receive a frozen `published_results` snapshot that contains only student-facing fields.
* Files are only reachable through authorised endpoints; storage paths are random.
* Student identity is never sent to the model (scripts are referred to by anonymous code, and
  pre-answer header segments are excluded).
