"""Worker runtime: N job threads + a periodic runner thread.

    python -m resolve.worker.main

- Auto-imports every module in `resolve.worker.handlers` (later sessions add handlers there).
- Jobs with no registered handler are never claimed; they stay `queued` and are reported at
  WARNING once a minute, so handlers added later still find them.
- Periodic jobs are enqueued with idempotency key `name:epoch_bucket` (one run per bucket even
  with several workers).
- SIGTERM/SIGINT: stop claiming, let running jobs finish, exit.
"""

from __future__ import annotations

import importlib
import pkgutil
import signal
import threading
import time
from datetime import UTC, datetime

from resolve.core import jobs
from resolve.core.db import session_scope
from resolve.core.logging import configure_logging, get_logger
from resolve.core.settings import get_settings
from resolve.core.tracing import init_tracing

log = get_logger("resolve.worker")

POLL_IDLE_S = 1.0
UNHANDLED_REPORT_EVERY_S = 60


def import_handlers() -> list[str]:
    import resolve.worker.handlers as pkg

    loaded = []
    for mod in pkgutil.iter_modules(pkg.__path__, prefix=pkg.__name__ + "."):
        importlib.import_module(mod.name)
        loaded.append(mod.name)
    return loaded


class Worker:
    def __init__(self, concurrency: int | None = None):
        self.concurrency = concurrency or get_settings().worker_concurrency
        self.stop = threading.Event()
        self.threads: list[threading.Thread] = []

    # -- job threads
    def _job_loop(self, idx: int) -> None:
        worker_id = jobs.default_worker_id(f"w{idx}")
        while not self.stop.is_set():
            try:
                job = jobs.claim_next(worker_id)
            except Exception:
                log.exception("claim failed")
                self.stop.wait(5)
                continue
            if job is None:
                self.stop.wait(POLL_IDLE_S)
                continue
            try:
                jobs.run_job(job, worker_id)
            except Exception:  # run_job handles handler errors; this guards the loop itself
                log.exception("unexpected error running job", extra={"job_id": str(job.id)})

    # -- periodic runner
    def _periodic_loop(self) -> None:
        last_report = 0.0
        while not self.stop.is_set():
            now = time.time()
            for spec in jobs.registered_periodics():
                bucket = int(now // spec.every_seconds)
                try:
                    with session_scope() as db:
                        jobs.enqueue(
                            db,
                            spec.name,
                            payload={"bucket": bucket, "scheduled_at": datetime.now(UTC).isoformat()},
                            idempotency_key=f"{spec.name}:{bucket}",
                            max_attempts=1,
                        )
                except Exception:
                    log.exception("periodic enqueue failed", extra={"periodic": spec.name})
            if now - last_report >= UNHANDLED_REPORT_EVERY_S:
                last_report = now
                try:
                    with session_scope() as db:
                        counts = jobs.unhandled_queued_counts(db)
                    for job_type, n in counts.items():
                        log.warning(
                            "queued jobs have no registered handler; leaving them queued",
                            extra={"job_type": job_type, "count": n},
                        )
                except Exception:
                    log.exception("unhandled-job report failed")
            self.stop.wait(5)

    def start(self) -> None:
        for i in range(self.concurrency):
            t = threading.Thread(target=self._job_loop, args=(i,), name=f"job-{i}", daemon=True)
            t.start()
            self.threads.append(t)
        p = threading.Thread(target=self._periodic_loop, name="periodic", daemon=True)
        p.start()
        self.threads.append(p)

    def shutdown(self, *_args) -> None:
        if not self.stop.is_set():
            log.info("shutdown requested; finishing running jobs")
        self.stop.set()

    def join(self, timeout_s: float = 120) -> None:
        deadline = time.time() + timeout_s
        for t in self.threads:
            t.join(max(0.0, deadline - time.time()))


def main() -> None:
    configure_logging()
    init_tracing("resolve-worker")
    loaded = import_handlers()
    worker = Worker()
    log.info(
        "worker starting",
        extra={
            "concurrency": worker.concurrency,
            "handler_modules": loaded,
            "job_types": sorted(jobs.registered_handlers()),
            "periodics": [p.name for p in jobs.registered_periodics()],
        },
    )
    signal.signal(signal.SIGTERM, worker.shutdown)
    signal.signal(signal.SIGINT, worker.shutdown)
    worker.start()
    while not worker.stop.is_set():
        worker.stop.wait(1)
    worker.join()
    log.info("worker stopped")


if __name__ == "__main__":
    main()
