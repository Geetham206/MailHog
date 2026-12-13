"""Hash-chained, append-only audit log (CONTRACTS §5).

hash = sha256(prev_hash + canonical_json({ts, actor_type, actor_id, case_id, action, payload}))
Writes are serialised with pg_advisory_xact_lock(7001). Genesis prev_hash = "0" * 64.
A DB trigger (migration 0001) blocks UPDATE/DELETE/TRUNCATE on audit_events.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from resolve.core.models import AuditEvent

AUDIT_LOCK_KEY = 7001
GENESIS_HASH = "0" * 64


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def normalise_payload(payload: dict | None) -> dict:
    """Round-trip through JSON so what we hash is exactly what JSONB returns later."""
    return json.loads(_canonical(payload or {}))


def _ts_str(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat(timespec="microseconds")


def compute_hash(
    prev_hash: str,
    *,
    ts: datetime,
    actor_type: str,
    actor_id: UUID | str | None,
    case_id: UUID | str | None,
    action: str,
    payload: dict,
) -> str:
    body = {
        "ts": _ts_str(ts),
        "actor_type": str(actor_type),
        "actor_id": str(actor_id) if actor_id else None,
        "case_id": str(case_id) if case_id else None,
        "action": action,
        "payload": payload,
    }
    return hashlib.sha256((prev_hash + _canonical(body)).encode("utf-8")).hexdigest()


def record(
    db: Session,
    *,
    actor_type: str,
    actor_id: UUID | None,
    action: str,
    case_id: UUID | None = None,
    payload: dict | None = None,
) -> AuditEvent:
    """Append an audit event to the chain (inside the caller's transaction)."""
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_LOCK_KEY})
    prev = db.execute(select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1)).scalar()
    prev_hash = prev or GENESIS_HASH
    ts = datetime.now(UTC)
    norm = normalise_payload(payload)
    event = AuditEvent(
        ts=ts,
        actor_type=str(actor_type),
        actor_id=actor_id,
        case_id=case_id,
        action=action,
        payload=norm,
        prev_hash=prev_hash,
        hash=compute_hash(
            prev_hash,
            ts=ts,
            actor_type=actor_type,
            actor_id=actor_id,
            case_id=case_id,
            action=action,
            payload=norm,
        ),
    )
    db.add(event)
    db.flush()
    return event


def verify_chain(db: Session) -> tuple[bool, int | None]:
    """Recompute every hash in id order. Returns (ok, first_bad_id)."""
    prev_hash = GENESIS_HASH
    stmt = select(AuditEvent).order_by(AuditEvent.id.asc()).execution_options(yield_per=1000)
    for ev in db.execute(stmt).scalars():
        expected = compute_hash(
            prev_hash,
            ts=ev.ts,
            actor_type=ev.actor_type,
            actor_id=ev.actor_id,
            case_id=ev.case_id,
            action=ev.action,
            payload=ev.payload or {},
        )
        if ev.prev_hash != prev_hash or ev.hash != expected:
            return False, ev.id
        prev_hash = ev.hash
    return True, None
