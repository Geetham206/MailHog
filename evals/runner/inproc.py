"""In-process job runner for scripted evals: runs the case's due jobs with the real handlers, in this process
(so the scripted LLM patch applies), until none is due. Same claim rule as `jobs.claim_next`, restricted to
one case. Periodic sweeps are not run (suites call them explicitly when they need them)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select, update

from resolve.core import jobs
from resolve.core.db import session_scope
from resolve.core.models import Job

_loaded = False


def load_handlers() -> None:
    global _loaded
    if _loaded:
        return
    from resolve.agent import approval_actions, registry
    from resolve.pm import approval_actions as pm_actions
    from resolve.worker.main import import_handlers
    import_handlers()
    registry.load_tools()
    approval_actions.register_all()
    pm_actions.register_all()
    _loaded = True


def _claim_one(case_id: UUID, worker_id: str) -> Job | None:
    with session_scope() as db:
        now = datetime.now(UTC)
        jid = db.execute(select(Job.id).where(
            Job.case_id == case_id, Job.type.in_(list(jobs.registered_handlers())), Job.run_at <= now,
            or_(Job.status.in_(["queued", "failed"]), (Job.status == "running") & (Job.locked_until < now)),
        ).order_by(Job.run_at, Job.created_at).limit(1).with_for_update(skip_locked=True)).scalar()
        if jid is None:
            return None
        db.execute(update(Job).where(Job.id == jid).values(status="running", locked_by=worker_id,
                                                            locked_until=now + jobs.LEASE,
                                                            attempts=Job.attempts + 1))
    with session_scope() as db:
        job = db.get(Job, jid)
        db.refresh(job)
        db.expunge(job)
        return job


def drain(case_id: UUID, *, timeout_s: int = 600, max_jobs: int = 200, fast_retry: bool = True) -> bool:
    """Run due jobs for the case until none is due. True if it finished, False on timeout/job cap.
    fast_retry: a failed job's backoff is skipped (scripted runs have nothing to wait for)."""
    load_handlers()
    deadline = time.time() + timeout_s
    n = 0
    while time.time() < deadline and n < max_jobs:
        job = _claim_one(case_id, "eval-inproc")
        if job is None:
            if fast_retry:
                with session_scope() as db:
                    moved = db.execute(update(Job).where(Job.case_id == case_id, Job.status == "failed",
                                                         Job.run_at > datetime.now(UTC))
                                       .values(run_at=datetime.now(UTC)).returning(Job.id)).all()
                if moved:
                    continue
            return True
        jobs.run_job(job, "eval-inproc")
        n += 1
    return False
