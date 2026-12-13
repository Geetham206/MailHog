"""Case event publishing over Postgres LISTEN/NOTIFY (channel `case_events`).

NOTIFY is transactional, so events are delivered only after the caller's commit.
Payloads must stay under Postgres' 8000-byte limit: oversized `data` is truncated and
the event carries `truncated: true`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

CHANNEL = "case_events"
MAX_PAYLOAD_BYTES = 7500  # headroom below the 8000-byte hard limit


def _dumps(obj: Any) -> str:
    return json.dumps(obj, default=str, ensure_ascii=False, separators=(",", ":"))


def _shrink(value: Any, max_str: int) -> Any:
    if isinstance(value, str):
        return value if len(value) <= max_str else value[:max_str] + "…"
    if isinstance(value, dict):
        return {k: _shrink(v, max_str) for k, v in value.items()}
    if isinstance(value, list):
        return [_shrink(v, max_str) for v in value[:20]]
    return value


def build_payload(case_id: UUID | str, type: str, data: dict) -> str:
    event = {"case_id": str(case_id), "type": type, "data": data or {}, "ts": datetime.now(UTC).isoformat()}
    raw = _dumps(event)
    if len(raw.encode("utf-8")) <= MAX_PAYLOAD_BYTES:
        return raw
    for max_str in (2000, 500, 120):
        event["data"] = _shrink(data, max_str)
        event["truncated"] = True
        raw = _dumps(event)
        if len(raw.encode("utf-8")) <= MAX_PAYLOAD_BYTES:
            return raw
    # Last resort: only identifiers survive; clients refetch over REST.
    keep = {k: v for k, v in (data or {}).items() if k in ("id", "message_id", "approval_id", "group_id", "status")}
    event["data"] = {**{k: str(v)[:100] for k, v in keep.items()}, "keys": list((data or {}).keys())[:50]}
    event["truncated"] = True
    return _dumps(event)


def publish(db: Session, case_id: UUID, type: str, data: dict) -> None:
    db.execute(text("SELECT pg_notify(:ch, :payload)"), {"ch": CHANNEL, "payload": build_payload(case_id, type, data)})
