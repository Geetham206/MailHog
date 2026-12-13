"""GET /cases/{id}/events — Server-Sent Events from `events.publish` (Postgres LISTEN case_events)."""

from __future__ import annotations

import asyncio
import json
from uuid import UUID

import psycopg
from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from resolve.api.deps import get_case_or_404, user_from_token
from resolve.core.db import SessionLocal, psycopg_dsn
from resolve.core.events import CHANNEL
from resolve.core.logging import get_logger

router = APIRouter(tags=["events"])
log = get_logger(__name__)

HEARTBEAT_S = 15.0


def _sse(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


async def _stream(request: Request, case_id: str):
    yield _sse("ready", json.dumps({"case_id": case_id}))
    try:
        async with await psycopg.AsyncConnection.connect(psycopg_dsn(), autocommit=True) as conn:
            await conn.execute(f"LISTEN {CHANNEL}")
            while not await request.is_disconnected():
                got_any = False
                async for note in conn.notifies(timeout=HEARTBEAT_S):
                    try:
                        evt = json.loads(note.payload)
                    except ValueError:
                        continue
                    if evt.get("case_id") != case_id:
                        continue
                    got_any = True
                    yield _sse(evt.get("type", "message"), note.payload)
                    if await request.is_disconnected():
                        return
                if not got_any:
                    yield ": heartbeat\n\n"
    except asyncio.CancelledError:
        return
    except Exception:
        log.exception("SSE stream failed", extra={"case_id": case_id})
        yield _sse("error", json.dumps({"error": "stream interrupted; reconnect"}))


@router.get("/cases/{case_id}/events")
def case_events(case_id: UUID, request: Request, token: str | None = Query(default=None)) -> StreamingResponse:
    """Auth via `?token=` (EventSource cannot send headers) or a Bearer header.

    The DB session is opened and closed here, before streaming, so a long-lived SSE client
    does not hold a pooled connection; the stream uses its own LISTEN connection.
    """
    auth = request.headers.get("authorization", "")
    bearer_token = auth[7:] if auth.lower().startswith("bearer ") else None
    with SessionLocal() as db:
        user = user_from_token(db, token or bearer_token)
        case = get_case_or_404(db, case_id, user)  # RBAC check once, before the stream starts
        case_key = str(case.id)
    return StreamingResponse(
        _stream(request, case_key),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
