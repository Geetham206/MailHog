"""Notification endpoints (Session 3): GET /notifications, POST /notifications/{id}/read."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_db
from resolve.core.models import Notification, User

router = APIRouter(tags=["notifications"])


def _out(n: Notification) -> dict:
    return {"id": str(n.id), "user_id": str(n.user_id), "case_id": str(n.case_id) if n.case_id else None,
            "title": n.title, "body": n.body, "channel": n.channel,
            "read_at": n.read_at.isoformat() if n.read_at else None,
            "created_at": n.created_at.isoformat() if n.created_at else None}


@router.get("/notifications")
def list_notifications(unread: bool = False, channel: str = "in_app", limit: int = Query(default=100, le=500),
                       db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> list[dict]:
    q = select(Notification).where(Notification.user_id == user.id)
    if channel:
        q = q.where(Notification.channel == channel)
    if unread:
        q = q.where(Notification.read_at.is_(None))
    return [_out(n) for n in db.execute(q.order_by(Notification.created_at.desc()).limit(limit)).scalars()]


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> dict:
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "notification not found")
    if n.read_at is None:
        n.read_at = datetime.now(UTC)
        db.flush()
    return _out(n)
