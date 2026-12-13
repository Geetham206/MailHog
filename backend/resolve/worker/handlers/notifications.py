"""Job handler `send_email` (Session 3): delivers one `email` notification row via SMTP (MailHog).

Enqueued by `BuiltinNotifier.notify(email=True)`; `run_at` is already deferred past quiet hours.
"""

from __future__ import annotations

from uuid import UUID

from resolve.core.jobs import JobContext, NonRetryableJobError, job_handler
from resolve.integrations.notifier import deliver_email, in_quiet_hours, next_send_time


@job_handler("send_email")
def send_email(ctx: JobContext) -> None:
    payload = ctx.job.payload or {}
    if not payload.get("notification_id"):
        raise NonRetryableJobError("send_email without notification_id")
    if in_quiet_hours():  # e.g. a retry that slipped into quiet hours: re-defer instead of sending
        from resolve.core import jobs

        with ctx.session() as db:
            jobs.enqueue(db, "send_email", case_id=ctx.job.case_id, run_at=next_send_time(), payload=payload,
                         idempotency_key=f"send_email:{payload['notification_id']}:deferred", max_attempts=4)
        return
    with ctx.session() as db:
        deliver_email(db, UUID(str(payload["notification_id"])), template=payload.get("template") or "notification",
                      context=payload.get("context") or {})
