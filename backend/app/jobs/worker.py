"""Worker threads. Run inside the API process (WORKER_ENABLED=true) or standalone:

    python -m app.jobs.worker
"""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
from contextlib import contextmanager

from ..config import settings
from ..db import SessionLocal, create_all
from . import handlers, queue

log = logging.getLogger(__name__)


class WorkerPool:
    def __init__(self, threads: int | None = None):
        self.threads = threads or settings.worker_threads
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for i in range(self.threads):
            t = threading.Thread(target=self._loop, name=f"pe-worker-{i}", daemon=True,
                                 args=(f"{socket.gethostname()}:{os.getpid()}:{i}",))
            t.start()
            self._threads.append(t)
        log.info("started %d worker thread(s)", self.threads)

    def stop(self, timeout: float = 5) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout)

    def _loop(self, worker_id: str) -> None:
        while not self._stop.is_set():
            try:
                worked = run_once(worker_id)
            except Exception:  # pragma: no cover - keep the worker alive
                log.exception("worker loop error")
                worked = False
            if not worked:
                self._stop.wait(settings.worker_poll_seconds)


@contextmanager
def _keep_lease(job_id: str, worker_id: str):
    """Renew the job's lease while it runs. A local model can take longer than one lease over a whole
    script; without this another worker would pick up the same job and evaluate it twice."""
    done = threading.Event()

    def renew() -> None:
        while not done.wait(max(settings.job_lease_seconds / 3, 0.05)):
            db = SessionLocal()
            try:
                if not queue.renew_lease(db, job_id, worker_id):
                    return
            except Exception as e:  # e.g. the database is briefly locked: try again next round
                log.warning("could not renew the lease of job %s: %s", job_id, type(e).__name__)
            finally:
                db.close()

    t = threading.Thread(target=renew, name=f"pe-lease-{job_id[:8]}", daemon=True)
    t.start()
    try:
        yield
    finally:
        done.set()
        t.join(20)


def run_once(worker_id: str = "inline") -> bool:
    """Claim and run a single job. Returns False when nothing was runnable."""
    db = SessionLocal()
    try:
        job = queue.claim_next(db, worker_id)
        if job is None:
            return False
        with _keep_lease(job.id, worker_id):
            handlers.execute(db, job)
        return True
    finally:
        db.close()


def drain(max_jobs: int = 10_000) -> int:
    """Run jobs synchronously until the queue is empty (tests and CLI)."""
    n = 0
    while n < max_jobs and run_once("drain"):
        n += 1
    return n


if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    create_all()
    pool = WorkerPool()
    pool.start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pool.stop()
