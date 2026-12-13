"""GET/POST /cases/{id}/messages. POST enqueues agent_turn (idempotency key = message id)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.api.schemas import MessageIn, MessageOut
from resolve.core import audit, events, jobs
from resolve.core.enums import AuthorType
from resolve.core.models import CaseWatcher, Message, User
from resolve.core.rbac import require

router = APIRouter(tags=["messages"])


@router.get("/cases/{case_id}/messages", response_model=list[MessageOut])
def list_messages(
    case_id: UUID,
    limit: int = Query(default=500, le=2000),
    db: Session = Depends(get_db, scope="function"),
    user: User = Depends(current_user),
) -> list[MessageOut]:
    case = get_case_or_404(db, case_id, user)
    rows = db.execute(
        select(Message).where(Message.case_id == case.id).order_by(Message.created_at.asc()).limit(limit)
    ).scalars()
    return [MessageOut.model_validate(m) for m in rows]


@router.post("/cases/{case_id}/messages", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def post_message(
    case_id: UUID, body: MessageIn, db: Session = Depends(get_db, scope="function"), user: User = Depends(require("case.message"))
) -> MessageOut:
    case = get_case_or_404(db, case_id, user)
    msg = Message(case_id=case.id, author_type=AuthorType.user.value, author_id=user.id, body=body.body, meta={})
    db.add(msg)
    if db.get(CaseWatcher, (case.id, user.id)) is None:
        db.add(CaseWatcher(case_id=case.id, user_id=user.id))
    db.flush()
    db.refresh(msg)
    audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="message.created",
                 case_id=case.id, payload={"message_id": str(msg.id), "length": len(msg.body)})
    events.publish(
        db, case.id, "message.created",
        {"id": str(msg.id), "author_type": msg.author_type, "author_id": str(user.id), "body": msg.body,
         "created_at": msg.created_at.isoformat()},
    )
    jobs.enqueue(db, "agent_turn", case_id=case.id, payload={"trigger": "message", "message_id": str(msg.id)},
                 idempotency_key=str(msg.id))
    return MessageOut.model_validate(msg)
