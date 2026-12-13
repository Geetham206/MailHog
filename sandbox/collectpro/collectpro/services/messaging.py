"""WhatsApp messaging (mock provider)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from collectpro.models import WaMessage, WaTemplate
from collectpro.services.config import ConfigNotFound, get_config
from collectpro.timeutil import as_utc

DEFAULT_TEMPLATE_KEY = "messaging.default_template"


def default_template(session: Session, env: str = "staging") -> str:
    try:
        return str(get_config(session, DEFAULT_TEMPLATE_KEY, "global", env))
    except ConfigNotFound:
        return "payment_reminder_v1"


def list_templates(session: Session) -> list[dict]:
    rows = session.query(WaTemplate).order_by(WaTemplate.name).all()
    return [{"name": t.name, "status": t.status, "rejection_reason": t.rejection_reason} for t in rows]


def list_messages(session: Session, status: str | None = None, since: datetime | None = None,
                  limit: int = 200) -> list[dict]:
    q = session.query(WaMessage)
    if status:
        q = q.filter(WaMessage.status == status)
    if since:
        q = q.filter(WaMessage.created_at >= as_utc(since))
    rows = q.order_by(WaMessage.created_at.desc()).limit(limit).all()
    return [
        {
            "id": m.id,
            "customer_id": m.customer_id,
            "template": m.template,
            "status": m.status,
            "error_code": m.error_code,
            "created_at": as_utc(m.created_at).isoformat(),
        }
        for m in rows
    ]


def send_reminder(session: Session, customer_id: int, env: str = "staging", now: datetime | None = None) -> WaMessage:
    """Send a payment reminder using the configured default template."""
    name = default_template(session, env)
    template = session.get(WaTemplate, name)
    if template is None:
        status, error = "FAILED", "TEMPLATE_NOT_FOUND"
    elif template.status != "APPROVED":
        status, error = "FAILED", f"TEMPLATE_{template.status}"
    else:
        status, error = "SENT", None
    msg = WaMessage(customer_id=customer_id, template=name, status=status, error_code=error,
                    created_at=now or datetime.now(UTC))
    session.add(msg)
    session.flush()
    return msg


def mark_delivered(session: Session, message_id: int) -> None:
    msg = session.get(WaMessage, message_id)
    if msg is not None and msg.status == "SENT":
        msg.status = "DELIVERED"
        session.flush()
