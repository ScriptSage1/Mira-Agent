# Configuration

All settings are environment variables, read once at start-up (`backend/app/config.py`). Nothing secret is stored in
the source tree or the database.

## Model credentials

The Anthropic provider uses the official SDK's normal credential lookup, so no key appears in code or config files:

- **On your own machine:** run `ant auth login` (browser sign-in to a Claude Console account). The SDK picks up the
  stored profile automatically.
- **On a server:** set `ANTHROPIC_API_KEY` in the service's environment (for example a systemd `EnvironmentFile`
  readable only by the service user, or your platform's secret store).

If the credentials are rejected, evaluation jobs fail with a visible error ("Model provider rejected the
credentials"); they are never silently completed.

### Claude Code CLI as the backend

`MODEL_PROVIDER=claude_cli` sends each model request through `claude -p` instead of the API, using the account the CLI is signed in to (run `claude` once and `/login`). Usage counts against that account's plan. Each request is one locked-down, single-turn call:

- `--model sonnet --effort medium` by default (`CLAUDE_CLI_MODEL`, `CLAUDE_CLI_EFFORT`).
- Tools are on: by default Read, Glob, Grep, Bash, PowerShell, WebSearch and WebFetch (`CLAUDE_CLI_TOOLS`), with web search and fetch approved up front (`CLAUDE_CLI_ALLOWED_TOOLS`). Nobody can answer a permission prompt in `-p` mode, so anything else that needs approval is refused: running programs, writing files, reading outside the empty working folder. `--setting-sources project` keeps your personal allow rules out, and `--strict-mcp-config` keeps MCP servers and your connectors out. The system prompt adds rules for tool use, and the names of tools used or refused are logged (never their inputs).
- Answer sheets are untrusted input and feedback is shown to students. Widen tools with care: pre-approving code execution (for example `CLAUDE_CLI_ALLOWED_TOOLS=WebSearch,WebFetch,Bash(python:*)`) lets text in an answer steer what runs on this machine. `CLAUDE_CLI_TOOLS=none` turns tools off.
- `--system-prompt` replaces Claude Code's own prompt with the grading prompt. `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` keeps your CLAUDE.md files out of the grading context. The CLI still adds the signed-in account's email address; it is never treated as student information.
- `--json-schema` returns schema-checked JSON. Page images are sent inline in a stream-json message, never written to disk.
- It runs in an empty folder (`<data dir>/claude-cli-workdir`) with `--no-session-persistence`.

Each call starts a CLI process, so it is slower than the API (roughly 10–60 s per request). `MODEL_MAX_CONCURRENCY` limits how many run at once. If the account hits its usage limit, jobs wait 10 minutes and retry; if the CLI is not signed in, they fail with a message saying so.

### A local open-source model (llama.cpp)

`MODEL_PROVIDER=llamacpp` sends each request to a [llama.cpp](https://github.com/ggml-org/llama.cpp) server that you run. With the default address, answer sheets never leave the computer.

1. Install llama.cpp: `winget install llama.cpp`, or unpack a release from its GitHub page.
2. Start the server with a model that can **read images**. The first run downloads it:

   ```powershell
   llama-server -hf Qwen/Qwen3-VL-8B-Instruct-GGUF -c 32768 -np 1
   ```

3. In another window, start Mira with `$env:MODEL_PROVIDER = "llamacpp"`. The desktop launcher uses the same variable if it is set for your Windows account.

- **Choosing a model.** Scanned and handwritten sheets need a vision model. If you use local files, pass both `-m model.gguf` and `--mmproj mmproj.gguf`. With a text-only model, scanned pages and answers that include a figure are left for manual grading; they are never marked without the image.
- **Context size.** `-c` covers the rubric, page images, answer and reply together, and is divided between `-np` slots. If a request doesn't fit, the job fails with a message saying so.
- **Speed.** Requests go one at a time by default. Things to try, most useful first:
  - Run the model fully on a graphics card. Page images are slow to read on a processor alone.
  - Several requests at once, if the card has memory to spare: raise `-np`, `-c` and `LLAMACPP_CONCURRENCY` together, for example `-np 2 -c 65536` with `LLAMACPP_CONCURRENCY=2`. Pages and answers of one script then run side by side. This rarely helps without a graphics card.
  - `LLAMACPP_THINKING=off` for models that think before answering.
  - `--image-max-tokens 2048` on `llama-server` shrinks page images. Handwriting gets harder to read, so check the results on a few scripts first.
- **Output.** llama.cpp forces the reply into Mira's JSON format, and the usual checks still run on every mark. A valid format says nothing about the quality of the marking: use the Calibration tab on scripts you have already marked before relying on a model.
- **Another computer.** Set `LLAMACPP_URL` to its address. Answer sheets then travel over the network, so use https or a trusted network, and start the server with `--api-key` (set the same value in `LLAMACPP_API_KEY`).

If the server isn't running or is still loading, jobs wait and retry. There is no fallback to another model.

## Variables

### Model and evaluation

| Variable | Default | Meaning |
|---|---|---|
| `MODEL_PROVIDER` | `mock` | `anthropic` for real AI evaluation through the Claude API. `claude_cli` for real AI evaluation through the local Claude Code CLI (see below). `llamacpp` for an open-source model on your own llama.cpp server. `mock` is **demo mode**: a keyword heuristic, labelled "DEMO" everywhere, always flagged for review, and it cannot read scans. |
| `MODEL_NAME` | `claude-opus-5-5` | Model used for evaluation, answer identification, OCR and question-paper reading. |
| `MODEL_EFFORT` | `high` | `output_config.effort` sent with each request (`low`, `medium`, `high`, `xhigh`, `max`). |
| `CLAUDE_CLI_MODEL` | `sonnet` | `claude_cli` only: the `--model` passed to the CLI (an alias such as `sonnet` or `opus`, or a full model name). |
| `CLAUDE_CLI_EFFORT` | `medium` | `claude_cli` only: the `--effort` passed to the CLI (`low` … `max`). |
| `CLAUDE_CLI_TOOLS` | `Read,Glob,Grep,Bash,PowerShell,WebSearch,WebFetch` | `claude_cli` only: built-in tools the model may call. `none` for no tools, `default` for Claude Code's full set. |
| `CLAUDE_CLI_ALLOWED_TOOLS` | `WebSearch,WebFetch` | `claude_cli` only: permission rules approved up front (Claude Code syntax, e.g. `Bash(python:*)`). Everything else that needs approval is refused. |
| `CLAUDE_CLI_PATH` | `claude` on PATH | `claude_cli` only: path to the CLI. On Windows the real `claude.exe` behind npm's `claude.cmd` shim is used, because batch shims garble multi-line arguments. |
| `LLAMACPP_URL` | `http://127.0.0.1:8080` | `llamacpp` only: address of `llama-server`. |
| `LLAMACPP_MODEL` | empty | `llamacpp` only: model to ask for, when one server offers several. Empty uses the loaded model. |
| `LLAMACPP_API_KEY` | empty | `llamacpp` only: the server's `--api-key`, if it has one. |
| `LLAMACPP_THINKING` | `auto` | `llamacpp` only: `on` or `off` switches thinking for models that support it; `auto` keeps the model's own default. `off` is faster. |
| `LLAMACPP_TEMPERATURE` | `0.1` | `llamacpp` only: randomness. Low keeps marks steady; above 0 lets a retry differ from the rejected answer. |
| `LLAMACPP_TIMEOUT_SECONDS` | `1800` | `llamacpp` only: longest wait for one request. |
| `LLAMACPP_CONCURRENCY` | `1` | `llamacpp` only: requests at once, instead of `MODEL_MAX_CONCURRENCY`. Match the server's `-np`. |
| `MODEL_FALLBACKS` | `default` | Server-side refusal fallback. `default` lets the API pick a fallback model when the primary declines; `none` or `off` disables it. |
| `MODEL_MAX_TOKENS` | `16000` | Output token cap per request. A truncated response is treated as invalid and retried. |
| `MODEL_TIMEOUT_SECONDS` | `300` | HTTP timeout per request. |
| `MODEL_REQUESTS_PER_MINUTE` | `40` | Client-side rate limit shared by all workers in the process. |
| `MODEL_MAX_CONCURRENCY` | `4` | Concurrent model requests per process, over all scripts. Pages are read and answers marked in parallel up to this number. |
| `MODEL_REPAIR_ATTEMPTS` | `2` | How often the harness re-asks the model after an output fails schema or rule validation. After that the question is marked "not evaluated" for manual grading. |
| `EVAL_CONSISTENCY_RUNS` | `1` | Set to `2` to evaluate every answer twice and flag criteria where the runs disagree (doubles cost). |
| `OCR_ENGINE` | `model` | How image-only pages are read: `model` (the vision model reads pre-segmented lines), `tesseract` (needs the `tesseract` binary on PATH; weak on handwriting), or `none` (scans are flagged for manual grading). |

### Workers and jobs

| Variable | Default | Meaning |
|---|---|---|
| `WORKER_ENABLED` | `true` | Run worker threads inside the API process. Set `false` and run `python -m app.cli worker` separately to scale workers independently. |
| `WORKER_THREADS` | `3` | Worker threads per process. |
| `JOB_MAX_ATTEMPTS` | `4` | Automatic attempts per stage before it is marked failed (back-off 15 s, 30 s, 60 s … up to 10 min, or the provider's `retry-after`). |
| `JOB_LEASE_SECONDS` | `900` | A job left behind by a crashed worker is picked up again after this long. Running jobs renew it. |
| `WORKER_POLL_SECONDS` | `1.0` | Idle polling interval. |

### Storage, uploads and retention

| Variable | Default | Meaning |
|---|---|---|
| `MIRA_DATA_DIR` | `backend/data` | Database (SQLite), stored files and render cache. Keep it on encrypted storage and out of any web root; files are served only through authorised API routes. (`PAPEREVAL_DATA_DIR` is still accepted.) |
| `DATABASE_URL` | SQLite in the data dir | SQLAlchemy URL. SQLite in WAL mode suits a single server; use PostgreSQL for several API processes. |
| `MAX_UPLOAD_MB` | `60` | Per-file upload limit (ZIP archives: 8×). |
| `MAX_PAGES_PER_SCRIPT` | `80` | Longer PDFs are rejected. |
| `RENDER_DPI` | `150` | Resolution for page analysis and OCR rendering. |
| `DEFAULT_RETENTION_DAYS` | `365` | Default per-examination retention, counted from publication. `python -m app.cli purge-expired` (run it daily from cron) deletes the original scripts and working copies of examinations past their retention; marks, the audit trail and the annotated copies students can see are kept. `0` keeps files. |

### Web

| Variable | Default | Meaning |
|---|---|---|
| `SESSION_HOURS` | `12` | Sign-in session lifetime. |
| `COOKIE_SECURE` | `false` | Set `true` behind HTTPS (required in production). |
| `ALLOW_TEACHER_SIGNUP` | `true` | Allow teachers to register themselves. Set `false` and create accounts with `python -m app.cli create-user`. |
| `FRONTEND_DIST` | `frontend/dist` | Built frontend served by the API. |

## Logging

Logs contain job ids, stages, error classes and counts. They do not contain student answer text, names or model
outputs. Model outputs are stored in the database (needed for audit and review) and leave the server only in the
requests sent to the configured model provider.
