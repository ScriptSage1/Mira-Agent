"""Application settings, read once from environment variables.

Every variable is documented in docs/CONFIGURATION.md. Secrets (API keys) are never
read from source code; the Anthropic SDK resolves its own credentials from the
environment (ANTHROPIC_API_KEY or an `ant auth login` profile).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Explicit environment settings (including tests and offline rehearsal) take precedence.
load_dotenv(BASE_DIR / ".env.local", override=False)


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw not in (None, "") else default


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw not in (None, "") else default


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("MIRA_DATA_DIR") or os.environ.get("PAPEREVAL_DATA_DIR") or BASE_DIR / "data"))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))

    # Model provider: "anthropic" (Claude API), "claude_cli" (local Claude Code CLI),
    # "llamacpp" (open-source model on a llama.cpp server) or "mock" (demo mode, not AI).
    model_provider: str = field(default_factory=lambda: os.environ.get("MODEL_PROVIDER", "mock"))
    model_name: str = field(default_factory=lambda: os.environ.get("MODEL_NAME", "claude-opus-5-5"))
    model_effort: str = field(default_factory=lambda: os.environ.get("MODEL_EFFORT", "high"))
    model_fallbacks: str = field(default_factory=lambda: os.environ.get("MODEL_FALLBACKS", "default"))
    # Claude Code CLI provider (MODEL_PROVIDER=claude_cli): runs `claude -p` with the CLI's own sign-in.
    claude_cli_model: str = field(default_factory=lambda: os.environ.get("CLAUDE_CLI_MODEL", "sonnet"))
    claude_cli_effort: str = field(default_factory=lambda: os.environ.get("CLAUDE_CLI_EFFORT", "medium"))
    claude_cli_path: str = field(default_factory=lambda: os.environ.get("CLAUDE_CLI_PATH", ""))
    # Built-in tools the model may use ("none" for no tools, "default" for Claude Code's full set), and the
    # permission rules approved up front. In -p mode anything else that needs approval is refused.
    claude_cli_tools: str = field(default_factory=lambda: os.environ.get(
        "CLAUDE_CLI_TOOLS", "Read,Glob,Grep,Bash,PowerShell,WebSearch,WebFetch"))
    claude_cli_allowed_tools: str = field(default_factory=lambda: os.environ.get(
        "CLAUDE_CLI_ALLOWED_TOOLS", "WebSearch,WebFetch"))
    # llama.cpp provider (MODEL_PROVIDER=llamacpp): talks to a running llama-server.
    llamacpp_url: str = field(default_factory=lambda: os.environ.get("LLAMACPP_URL", "http://127.0.0.1:8080"))
    llamacpp_model: str = field(default_factory=lambda: os.environ.get("LLAMACPP_MODEL", ""))
    llamacpp_api_key: str = field(default_factory=lambda: os.environ.get("LLAMACPP_API_KEY", ""), repr=False)
    llamacpp_thinking: str = field(default_factory=lambda: os.environ.get("LLAMACPP_THINKING", "auto"))
    llamacpp_temperature: float = field(default_factory=lambda: _float("LLAMACPP_TEMPERATURE", 0.1))
    llamacpp_timeout_s: float = field(default_factory=lambda: _float("LLAMACPP_TIMEOUT_SECONDS", 1800.0))
    llamacpp_concurrency: int = field(default_factory=lambda: _int("LLAMACPP_CONCURRENCY", 1))
    model_max_tokens: int = field(default_factory=lambda: _int("MODEL_MAX_TOKENS", 16000))
    model_timeout_s: float = field(default_factory=lambda: _float("MODEL_TIMEOUT_SECONDS", 300.0))
    model_requests_per_minute: int = field(default_factory=lambda: _int("MODEL_REQUESTS_PER_MINUTE", 40))
    model_max_concurrency: int = field(default_factory=lambda: _int("MODEL_MAX_CONCURRENCY", 4))
    # How many times the harness re-asks the model after a schema/validation failure.
    model_repair_attempts: int = field(default_factory=lambda: _int("MODEL_REPAIR_ATTEMPTS", 2))
    # 2 = evaluate each answer twice and flag disagreements (costs twice as much).
    eval_consistency_runs: int = field(default_factory=lambda: _int("EVAL_CONSISTENCY_RUNS", 1))

    # OCR for image-only pages: "model" (vision model reads segmented lines),
    # "tesseract" (requires the tesseract binary) or "none".
    ocr_engine: str = field(default_factory=lambda: os.environ.get("OCR_ENGINE", "model"))

    # Background workers.
    worker_enabled: bool = field(default_factory=lambda: _bool("WORKER_ENABLED", True))
    worker_threads: int = field(default_factory=lambda: _int("WORKER_THREADS", 3))
    job_max_attempts: int = field(default_factory=lambda: _int("JOB_MAX_ATTEMPTS", 4))
    job_lease_seconds: int = field(default_factory=lambda: _int("JOB_LEASE_SECONDS", 900))
    worker_poll_seconds: float = field(default_factory=lambda: _float("WORKER_POLL_SECONDS", 1.0))

    # Uploads.
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 60))
    max_pages_per_script: int = field(default_factory=lambda: _int("MAX_PAGES_PER_SCRIPT", 80))
    render_dpi: int = field(default_factory=lambda: _int("RENDER_DPI", 150))

    # Auth.
    session_hours: int = field(default_factory=lambda: _int("SESSION_HOURS", 12))
    cookie_secure: bool = field(default_factory=lambda: _bool("COOKIE_SECURE", False))
    allow_self_signup: bool = field(default_factory=lambda: _bool("ALLOW_TEACHER_SIGNUP", True))

    # Retention: default days to keep uploaded scripts after publication (0 = keep).
    default_retention_days: int = field(default_factory=lambda: _int("DEFAULT_RETENTION_DAYS", 365))

    frontend_dist: Path = field(default_factory=lambda: Path(os.environ.get(
        "FRONTEND_DIST", BASE_DIR.parent / "frontend" / "dist")))

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        if not self.database_url:
            self.database_url = f"sqlite:///{(self.data_dir / 'mira-agent.db').as_posix()}"

    @property
    def storage_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def is_mock_provider(self) -> bool:
        return self.model_provider.lower() == "mock"


settings = Settings()


def reload_settings(**overrides) -> Settings:
    """Replace the global settings (used by tests and the CLI)."""
    global settings
    new = Settings()
    for k, v in overrides.items():
        setattr(new, k, v)
    new.__post_init__()
    settings.__dict__.update(new.__dict__)
    return settings
