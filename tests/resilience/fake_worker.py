"""A worker process for the kill test: runs ONE agent_turn job (by id) with a scripted fake LLM.

    python -m tests.resilience.fake_worker <job_id> first|second

`first`: step 1 records a fact + posts a progress message (side effects), step 2 prints HANG and sleeps
(the test SIGKILLs the process here, after the step-1 checkpoint). `second`: finishes the turn.
"""

from __future__ import annotations

import os
import sys
import time
from datetime import UTC, datetime

os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

from sqlalchemy import or_, update  # noqa: E402

from resolve.core import jobs, llm  # noqa: E402
from resolve.core.db import session_scope  # noqa: E402
from resolve.core.models import Job  # noqa: E402
from tests.fake_llm import FakeLLM, text, tool_use  # noqa: E402


def hang(call):
    print("HANG", flush=True)
    time.sleep(600)


def claim_by_id(job_id: str, worker_id: str) -> Job | None:
    """Same claim rule as jobs.claim_next, restricted to one job."""
    with session_scope() as db:
        now = datetime.now(UTC)
        res = db.execute(update(Job).where(
            Job.id == job_id,
            or_(Job.status.in_(["queued", "failed"]),
                (Job.status == "running") & (Job.locked_until < now)),
        ).values(status="running", locked_by=worker_id, locked_until=now + jobs.LEASE,
                 attempts=Job.attempts + 1).returning(Job.id))
        if res.scalar() is None:
            return None
        job = db.get(Job, job_id)
        db.refresh(job)
        db.expunge(job)
        return job


def main() -> int:
    job_id, mode = sys.argv[1], sys.argv[2]
    import resolve.worker.handlers.agent  # noqa: F401  (registers agent_turn)
    if mode == "first":
        script = [[tool_use("record_fact", {"key": "example_date", "value": "2026-11-30", "source": "user",
                                            "confidence": 0.9, "evidence_id": None, "supersedes_fact_id": None}),
                   tool_use("post_message", {"text": "Interim update: looking at 30 Nov now."})],
                  hang]
    else:
        script = [[text("Finished after the restart.")]]
    llm.complete = FakeLLM(script).complete
    job = claim_by_id(job_id, f"fake-worker-{mode}")
    if job is None:
        print("NOT_CLAIMABLE", flush=True)
        return 3
    print("CLAIMED", flush=True)
    jobs.run_job(job, f"fake-worker-{mode}")
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
