"""Durable job queue on Postgres (CONTRACTS §5).

- `enqueue` honours `idempotency_key` (unique): a second enqueue returns the existing job id.
- Handlers register with `@job_handler(type)`; periodic jobs with `@periodic(name, every_seconds)`.
- Claiming is lease-based: `FOR UPDATE SKIP LOCKED`, `locked_until = now() + 5 min`. A running job
  whose lease expired (worker crash) is claimable again and resumes from its checkpoint.
- Retry: exponential backoff 2^attempts * 10 s (max 10 min). After max_attempts → `dead`,
  audit `job.dead`, and enqueue `job_dead` for human attention.
- Jobs whose type has no registered handler are never claimed: they stay `queued`.
"""

from __future__ import annotations

import socket
import threading
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from resolve.core import audit
from resolve.core.db import SessionLocal, session_scope
from resolve.core.enums import AuthorType, JobStatus
from resolve.core.logging import get_logger, log_context
from resolve.core.models import Job
from resolve.core.tracing import get_tracer

log = get_logger(__name__)

LEASE = timedelta(minutes=5)
MAX_BACKOFF_S = 600
JOB_DEAD = "job_dead"

JobFn = Callable[["JobContext"], None]


@dataclass(frozen=True)
class PeriodicSpec:
    name: str
    every_seconds: int
    fn: JobFn


_HANDLERS: dict[str, JobFn] = {}
_PERIODIC: dict[str, PeriodicSpec] = {}


class NonRetryableJobError(Exception):
    """Raise from a handler to dead-letter the job immediately (no further retries)."""


# ---------------------------------------------------------------- registries
def job_handler(type: str):
    def deco(fn: JobFn) -> JobFn:
        if type in _HANDLERS and _HANDLERS[type] is not fn:
            log.warning("job handler replaced", extra={"job_type": type})
        _HANDLERS[type] = fn
        return fn

    return deco


def periodic(name: str, every_seconds: int):
    """Register fn(ctx) to run every `every_seconds`. The job type equals `name`."""

    def deco(fn: JobFn) -> JobFn:
        _PERIODIC[name] = PeriodicSpec(name=name, every_seconds=int(every_seconds), fn=fn)
        _HANDLERS[name] = fn
        return fn

    return deco


def registered_handlers() -> dict[str, JobFn]:
    return dict(_HANDLERS)


def registered_periodics() -> list[PeriodicSpec]:
    return list(_PERIODIC.values())


# ---------------------------------------------------------------- enqueue
def enqueue(
    db: Session,
    type: str,
    *,
    case_id: UUID | None = None,
    payload: dict | None = None,
    run_at: datetime | None = None,
    idempotency_key: str | None = None,
    max_attempts: int = 5,
) -> UUID:
    values: dict[str, Any] = {
        "type": type,
        "case_id": case_id,
        "payload": payload or {},
        "status": JobStatus.queued.value,
        "max_attempts": max_attempts,
        "idempotency_key": idempotency_key,
    }
    if run_at is not None:
        values["run_at"] = run_at
    stmt = insert(Job).values(**values)
    if idempotency_key:
        stmt = stmt.on_conflict_do_nothing(index_elements=["idempotency_key"])
    job_id = db.execute(stmt.returning(Job.id)).scalar()
    if job_id is None:  # idempotent duplicate
        job_id = db.execute(select(Job.id).where(Job.idempotency_key == idempotency_key)).scalar_one()
    return job_id


# ---------------------------------------------------------------- context
class JobContext:
    """Passed to every handler. `db_factory()` returns a new Session (caller manages it);
    `session()` is a commit/rollback context manager."""

    def __init__(self, job: Job, worker_id: str):
        self.job = job
        self.worker_id = worker_id
        self.db_factory = SessionLocal

    def session(self):
        return session_scope()

    @property
    def checkpoint(self) -> dict | None:
        return self.job.checkpoint

    def save_checkpoint(self, data: dict) -> None:
        """Persist progress (own transaction) and extend the lease."""
        with session_scope() as db:
            db.execute(
                update(Job)
                .where(Job.id == self.job.id)
                .values(checkpoint=data, locked_until=func.now() + LEASE, updated_at=func.now())
            )
        self.job.checkpoint = data

    def heartbeat(self) -> None:
        with session_scope() as db:
            db.execute(
                update(Job)
                .where(Job.id == self.job.id, Job.locked_by == self.worker_id)
                .values(locked_until=func.now() + LEASE)
            )


# ---------------------------------------------------------------- claim / run
def default_worker_id(suffix: str = "") -> str:
    return f"{socket.gethostname()}:{suffix or uuid.uuid4().hex[:6]}"


def claim_next(worker_id: str, types: list[str] | None = None) -> Job | None:
    """Claim one runnable job whose type has a registered handler."""
    types = types if types is not None else list(_HANDLERS)
    if not types:
        return None
    with session_scope() as db:
        now = func.now()
        runnable = (Job.status.in_([JobStatus.queued.value, JobStatus.failed.value]) & (Job.run_at <= now)) | (
            (Job.status == JobStatus.running.value) & (Job.locked_until < now)
        )
        job = db.execute(
            select(Job)
            .where(runnable, Job.type.in_(types))
            .order_by(Job.run_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if job is None:
            return None
        job.status = JobStatus.running.value
        job.locked_by = worker_id
        job.locked_until = datetime.now(UTC) + LEASE
        job.attempts = (job.attempts or 0) + 1
        db.flush()
        db.refresh(job)
        db.expunge(job)
        return job


def backoff_seconds(attempts: int) -> int:
    return min((2 ** max(attempts, 0)) * 10, MAX_BACKOFF_S)


def _heartbeat_loop(ctx: JobContext, stop: threading.Event, every_s: int = 60) -> None:
    while not stop.wait(every_s):
        try:
            ctx.heartbeat()
        except Exception:  # pragma: no cover - best effort
            log.exception("job heartbeat failed")


def run_job(job: Job, worker_id: str) -> None:
    fn = _HANDLERS.get(job.type)
    ctx = JobContext(job, worker_id)
    tracer = get_tracer("resolve.jobs")
    stop = threading.Event()
    hb = threading.Thread(target=_heartbeat_loop, args=(ctx, stop), daemon=True)
    with (
        log_context(job_id=str(job.id), case_id=str(job.case_id) if job.case_id else None),
        tracer.start_as_current_span("job.run", attributes={"job.type": job.type, "job.id": str(job.id)}),
    ):
        if fn is None:  # handler disappeared after claim: put it back untouched
            log.warning("no handler for claimed job; re-queueing", extra={"job_type": job.type})
            _requeue_without_attempt(job)
            return
        hb.start()
        try:
            log.info("job started", extra={"job_type": job.type, "attempt": job.attempts})
            fn(ctx)
        except Exception as exc:  # noqa: BLE001
            stop.set()
            _handle_failure(job, exc, retryable=not isinstance(exc, NonRetryableJobError))
            return
        finally:
            stop.set()
        _mark_succeeded(job)
        log.info("job succeeded", extra={"job_type": job.type})


def _requeue_without_attempt(job: Job) -> None:
    with session_scope() as db:
        db.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(
                status=JobStatus.queued.value,
                locked_by=None,
                locked_until=None,
                attempts=Job.attempts - 1,
                updated_at=func.now(),
            )
        )


def _mark_succeeded(job: Job) -> None:
    with session_scope() as db:
        db.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(status=JobStatus.succeeded.value, locked_by=None, locked_until=None, updated_at=func.now())
        )


def _handle_failure(job: Job, exc: BaseException, *, retryable: bool) -> None:
    err = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-8000:]
    with session_scope() as db:
        current = db.get(Job, job.id, with_for_update=True)
        if current is None:
            return
        if retryable and current.attempts < current.max_attempts:
            delay = backoff_seconds(current.attempts)
            current.status = JobStatus.failed.value
            current.run_at = datetime.now(UTC) + timedelta(seconds=delay)
            current.last_error = err
            current.locked_by = None
            current.locked_until = None
            log.warning(
                "job failed; will retry",
                extra={"job_type": job.type, "attempt": current.attempts, "retry_in_s": delay, "error": str(exc)},
            )
            return
        current.status = JobStatus.dead.value
        current.last_error = err
        current.locked_by = None
        current.locked_until = None
        audit.record(
            db,
            actor_type=AuthorType.system.value,
            actor_id=None,
            action="job.dead",
            case_id=current.case_id,
            payload={"job_id": str(current.id), "type": current.type, "attempts": current.attempts, "error": str(exc)[:500]},
        )
        if current.type != JOB_DEAD:
            enqueue(
                db,
                JOB_DEAD,
                case_id=current.case_id,
                payload={"job_id": str(current.id)},
                idempotency_key=f"job_dead:{current.id}",
            )
        log.error("job dead-lettered", extra={"job_type": job.type, "attempts": current.attempts, "error": str(exc)})


def unhandled_queued_counts(db: Session) -> dict[str, int]:
    """Queued jobs whose type has no registered handler (for WARNING logs)."""
    rows = db.execute(
        select(Job.type, func.count())
        .where(Job.status == JobStatus.queued.value, Job.type.not_in(list(_HANDLERS) or ["__none__"]))
        .group_by(Job.type)
    ).all()
    return {t: n for t, n in rows}
