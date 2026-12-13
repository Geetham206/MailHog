"""Ticket endpoints (Session 3): GET /tickets?case_id=&status=, GET /tickets/{id}, PATCH /tickets/{id}.

PATCH goes through the tracker adapter (audit `ticket.updated`, SSE `ticket.updated`, and
`ticket_status_changed` enqueued on a status change).
"""

from __future__ import annotations

import contextlib
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.core.enums import AuthorType, TicketStatus
from resolve.core.models import Case, Ticket, User
from resolve.core.rbac import can_view_case, require
from resolve.integrations.registry import get_adapters
from resolve.integrations.tracker import TrackerError, ticket_dict

router = APIRouter(tags=["tickets"])


class TicketPatchIn(BaseModel):
    status: TicketStatus | None = None
    assignee_id: UUID | None = None
    comment: str | None = None


@router.get("/tickets")
def list_tickets(case_id: UUID | None = None, status_: str | None = Query(default=None, alias="status"),
                 limit: int = Query(default=500, le=2000), db: Session = Depends(get_db, scope="function"),
                 user: User = Depends(current_user)) -> list[dict]:
    q = select(Ticket)
    if case_id:
        get_case_or_404(db, case_id, user)
        q = q.where(Ticket.case_id == case_id)
    if status_:
        q = q.where(Ticket.status == status_)
    rows = db.execute(q.order_by(Ticket.created_at).limit(limit)).scalars().all()
    visible: dict[UUID, bool] = {}
    out = []
    for t in rows:
        if t.case_id not in visible:
            case = db.get(Case, t.case_id)
            visible[t.case_id] = bool(case and can_view_case(user, case))
        if visible[t.case_id]:
            out.append(ticket_dict(t, db))
    return out


def _ticket_or_404(db: Session, ticket_id: str, user: User) -> Ticket:
    q = select(Ticket).where(Ticket.key == ticket_id)
    with contextlib.suppress(ValueError):
        q = select(Ticket).where((Ticket.id == UUID(ticket_id)) | (Ticket.key == ticket_id))
    t = db.execute(q).scalar_one_or_none()
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "ticket not found")
    get_case_or_404(db, t.case_id, user)
    return t


@router.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: str, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> dict:
    return ticket_dict(_ticket_or_404(db, ticket_id, user), db)


@router.patch("/tickets/{ticket_id}")
def patch_ticket(ticket_id: str, body: TicketPatchIn, db: Session = Depends(get_db, scope="function"),
                 user: User = Depends(require("ticket.write"))) -> dict:
    t = _ticket_or_404(db, ticket_id, user)
    fields: dict = {}
    if body.status is not None:
        fields["status"] = body.status.value
    if body.assignee_id is not None:
        if db.get(User, body.assignee_id) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "assignee not found")
        fields["assignee_id"] = body.assignee_id
    if not fields and not body.comment:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing to update")
    try:
        get_adapters().tracker.update(t.key, db=db, actor_type=AuthorType.user.value, actor_id=user.id,
                                      comment=body.comment, **fields)
    except TrackerError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    db.refresh(t)
    return ticket_dict(t, db)
