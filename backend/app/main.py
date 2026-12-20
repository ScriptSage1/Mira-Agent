from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import auth, exams, review, student, submissions
from .config import settings
from .db import create_all

log = logging.getLogger("mira_agent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    create_all()
    pool = None
    if settings.worker_enabled:
        from .jobs.worker import WorkerPool

        pool = WorkerPool()
        pool.start()
    if settings.is_mock_provider:
        log.warning("MODEL_PROVIDER=mock: DEMO MODE. Evaluations are keyword heuristics, not AI judgements.")
    yield
    if pool:
        pool.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="Mira Agent", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if resp.headers.get("content-type", "").startswith("text/html"):
            resp.headers["Cache-Control"] = "no-cache"
        if request.url.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # pragma: no cover
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Something went wrong on the server."}, status_code=500)

    for r in (auth.router, exams.router, submissions.router, review.router, student.router):
        app.include_router(r)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    dist = settings.frontend_dist
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
