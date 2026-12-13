"""Session 3 ownership jobs (E-0…E-9):

- `scheduler_tick` (periodic, every SCHEDULER_TICK_SECONDS): independent, idempotent sweeps — tickets, PRs,
  approvals, follow-ups, delivery, recurrence.
- `ticket_status_changed` `{ticket_id, from, to}`: milestone progress update; all tickets done → validation.
- `validation_run` `{case_id, kind}`: repro_rerun / metric_check / requester_confirmation, reopen on failure.
- `case_auto_close` `{case_id}`: closes a resolved case 3 days later unless the requester objected.
- `progress_digest` (periodic, daily): per-requester digest of open cases (email + in-app).
"""

from __future__ import annotations

from uuid import UUID

from resolve.core.db import session_scope
from resolve.core.enums import CaseStatus
from resolve.core.jobs import JobContext, NonRetryableJobError, job_handler, periodic
from resolve.core.logging import get_logger
from resolve.core.models import Case, Ticket
from resolve.core.settings import get_settings
from resolve.integrations.registry import get_adapters
from resolve.ownership import progress, sweeps, validation

log = get_logger("resolve.worker.ownership")

DAY_S = 24 * 3600


def _run_sweep(name: str, fn) -> dict:
    try:
        with session_scope() as db:
            return fn(db)
    except Exception as exc:  # noqa: BLE001 - sweeps are independent: one failure must not stop the others
        log.exception("sweep failed", extra={"sweep": name})
        return {"error": f"{exc.__class__.__name__}: {str(exc)[:300]}"}


def tick_sweeps() -> list[tuple[str, object]]:
    adapters = get_adapters()
    out: list[tuple[str, object]] = [
        ("tickets", sweeps.ticket_sweep),
        ("pull_requests", lambda db: sweeps.pr_sweep(db, adapters)),
        ("approvals", sweeps.approval_sweep),
        ("follow_ups", sweeps.followup_sweep),
        ("delivery", sweeps.delivery_sweep),
    ]
    from resolve.knowledge.recurrence import recurrence_sweep
    from resolve.knowledge.resolution_records import learning_sweep

    out.append(("recurrence", recurrence_sweep))
    out.append(("resolution_records", learning_sweep))
    return out


@periodic("scheduler_tick", every_seconds=get_settings().scheduler_tick_seconds)
def scheduler_tick(ctx: JobContext) -> None:
    results = {name: _run_sweep(name, fn) for name, fn in tick_sweeps()}
    acted = {k: v for k, v in results.items() if isinstance(v, dict) and any(
        isinstance(x, int) and x > 0 for x in v.values())}
    if acted or any("error" in (v or {}) for v in results.values()):
        log.info("scheduler tick", extra={"results": results})


@job_handler("ticket_status_changed")
def ticket_status_changed(ctx: JobContext) -> None:
    p = ctx.job.payload or {}
    with ctx.session() as db:
        t = db.get(Ticket, UUID(str(p["ticket_id"])))
        if t is None:
            raise NonRetryableJobError("ticket not found")
        case = db.get(Case, t.case_id)
        if case is None or case.status == CaseStatus.closed.value:
            return
        progress.milestone_update(db, case, t, p.get("from"), str(p.get("to")))
        if p.get("to") == "done" and case.status == CaseStatus.in_delivery.value and sweeps.delivery_complete(db, case):
            sweeps.enqueue_delivery_validation(db, case)


@job_handler("validation_run")
def validation_run(ctx: JobContext) -> None:
    p = ctx.job.payload or {}
    case_id = UUID(str(p.get("case_id") or ctx.job.case_id))
    with ctx.session() as db:
        case = db.get(Case, case_id)
        if case is None:
            raise NonRetryableJobError("case not found")
        try:
            result = validation.run(db, case, str(p.get("kind") or "requester_confirmation"), adapters=get_adapters())
        except validation.ValidationInfraError:
            raise  # retried with backoff; a dead job escalates the case (S2 job_dead handler)
        log.info("validation run", extra={"result": result})


@job_handler("case_auto_close")
def case_auto_close(ctx: JobContext) -> None:
    p = ctx.job.payload or {}
    with ctx.session() as db:
        case = db.get(Case, UUID(str(p.get("case_id") or ctx.job.case_id)))
        if case is not None:
            validation.auto_close(db, case)


@periodic("progress_digest", every_seconds=DAY_S)
def progress_digest(ctx: JobContext) -> None:
    with ctx.session() as db:
        n = progress.send_digests(db)
    log.info("progress digest sent", extra={"requesters": n})

