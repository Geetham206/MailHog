"""Notifier (CONTRACTS §5.2): in-app notifications plus email through SMTP (MailHog in dev).

`notify(user_id, title, body, *, case_id=None, email=False)`:
- always writes an `in_app` notifications row and publishes `notification.created` on the case;
- with `email=True` also writes an `email` row and enqueues a `send_email` job for it. The job renders
  plain-text + HTML (Jinja2 templates in `resolve/ownership/templates/`) and sends it via SMTP.
  Sending in a job keeps SMTP out of the caller's transaction (no email for a rolled-back action) and
  gives retries for free.
- Quiet hours 21:00–08:00 IST: emails created then are deferred (job `run_at`) to 08:00 IST. In-app
  notifications are never deferred.

Session handling: optional `db=` keyword, else the bound session, else its own transaction
(`integrations/session_binding.py`).
"""

from __future__ import annotations

import smtplib
from datetime import UTC, datetime, time, timedelta, timezone
from email.message import EmailMessage
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from jinja2 import Environment, FileSystemLoader
from sqlalchemy.orm import Session

from resolve.core import audit, events, jobs
from resolve.core.enums import AuthorType
from resolve.core.logging import get_logger
from resolve.core.models import Case, Notification, User
from resolve.core.settings import get_settings
from resolve.integrations.session_binding import resolve_session

log = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30), name="IST")  # no DST in India
QUIET_START = time(21, 0)
QUIET_END = time(8, 0)
FROM_ADDRESS = "Resolve <resolve@resolve.local>"
TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "ownership" / "templates"


def in_quiet_hours(now: datetime | None = None) -> bool:
    local = (now or datetime.now(UTC)).astimezone(IST).time()
    return local >= QUIET_START or local < QUIET_END


def next_send_time(now: datetime | None = None) -> datetime:
    """Now, or the next 08:00 IST when `now` falls inside quiet hours."""
    now = now or datetime.now(UTC)
    if not in_quiet_hours(now):
        return now
    local = now.astimezone(IST)
    day = local.date() if local.time() < QUIET_END else local.date() + timedelta(days=1)
    return datetime.combine(day, QUIET_END, tzinfo=IST).astimezone(UTC)


@lru_cache(maxsize=1)
def templates() -> Environment:
    return Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=False, trim_blocks=True,
                       lstrip_blocks=True)


def render_email(template: str, **ctx) -> tuple[str, str]:
    env = templates()
    text = env.get_template(f"{template}.txt.j2").render(**ctx)
    html = env.overlay(autoescape=True).get_template(f"{template}.html.j2").render(**ctx)
    return text, html


class BuiltinNotifier:
    def notify(self, user_id: UUID, title: str, body: str, *, case_id=None, email: bool = False,
               db: Session | None = None, template: str = "notification", context: dict | None = None) -> None:
        with resolve_session(db) as s:
            n = Notification(user_id=user_id, case_id=case_id, title=title[:300], body=body[:4000],
                             channel="in_app")
            s.add(n)
            s.flush()
            if case_id:
                events.publish(s, case_id, "notification.created",
                               {"notification_id": str(n.id), "user_id": str(user_id), "title": title[:300]})
            if not email:
                return
            mail = Notification(user_id=user_id, case_id=case_id, title=title[:300], body=body[:4000],
                                channel="email")
            s.add(mail)
            s.flush()
            send_at = next_send_time()
            deferred = send_at > datetime.now(UTC) + timedelta(seconds=5)
            jobs.enqueue(s, "send_email", case_id=case_id, run_at=send_at,
                         payload={"notification_id": str(mail.id), "template": template,
                                  "context": context or {}, "deferred_for_quiet_hours": deferred},
                         idempotency_key=f"send_email:{mail.id}", max_attempts=4)
            if deferred:
                audit.record(s, actor_type=AuthorType.system.value, actor_id=None, action="notification.deferred",
                             case_id=case_id, payload={"notification_id": str(mail.id), "user_id": str(user_id),
                                                       "send_at": send_at.isoformat(), "reason": "quiet_hours"})


def deliver_email(db: Session, notification_id: UUID, *, template: str = "notification",
                  context: dict | None = None) -> dict:
    """Render and send one email notification (called by the `send_email` job)."""
    n = db.get(Notification, notification_id)
    if n is None:
        return {"sent": False, "reason": "notification not found"}
    user = db.get(User, n.user_id)
    if user is None or not user.is_active or not user.email:
        return {"sent": False, "reason": "user inactive or without email"}
    case = db.get(Case, n.case_id) if n.case_id else None
    settings = get_settings()
    case_url = f"{settings.public_web_url.rstrip('/')}/cases/{case.id}" if case else None
    ctx = {"user": user, "title": n.title, "body": n.body, "case": case,
           "case_label": f"CASE-{case.number}" if case else None, "case_url": case_url, **(context or {})}
    text_body, html_body = render_email(template, **ctx)
    msg = EmailMessage()
    msg["Subject"] = n.title
    msg["From"] = FROM_ADDRESS
    msg["To"] = f"{user.name} <{user.email}>"
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        smtp.send_message(msg)
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="notification.emailed",
                 case_id=n.case_id, payload={"notification_id": str(n.id), "user_id": str(user.id),
                                             "subject": n.title[:200]})
    log.info("email sent", extra={"notification_id": str(n.id), "to_user": str(user.id)})
    return {"sent": True}
