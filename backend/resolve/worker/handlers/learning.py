"""Session 3 learning wiring loaded at worker start: context providers (lessons, PRD/decisions, tickets, people)
and the daily knowledge staleness job (F-6, F-7)."""

from __future__ import annotations

from resolve.core.jobs import JobContext, periodic
from resolve.core.logging import get_logger
from resolve.knowledge import feedback_examples

log = get_logger("resolve.worker.learning")

feedback_examples.register_all()


@periodic("knowledge_staleness", every_seconds=24 * 3600)
def knowledge_staleness(ctx: JobContext) -> None:
    with ctx.session() as db:
        result = feedback_examples.staleness_sweep(db)
    log.info("knowledge staleness sweep", extra={"result": result})
