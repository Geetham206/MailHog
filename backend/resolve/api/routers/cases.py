"""Cases: create, list (RBAC scoped), detail, watchers."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.api.schemas import CaseCreateIn, CaseOut, WatcherIn, WatcherOut
from resolve.core import audit, events, jobs
from resolve.core.enums import AuthorType, CaseStatus, CaseType
from resolve.core.models import Case, CaseWatcher, Classification, Message, User
from resolve.core.rbac import has_perm, require

router = APIRouter(tags=["cases"])


def case_out(db: Session, case: Case) -> CaseOut:
    latest = db.execute(
        select(Classification).where(Classification.case_id == case.id).order_by(Classification.version.desc()).limit(1)
    ).scalar_one_or_none()
    out = CaseOut.model_validate(case)
    if latest is not None:
        out.classification_label = latest.label
        out.classification_confidence = latest.confidence
    return out


def make_title(text: str) -> str:
    one_line = " ".join(text.split())
    return one_line[:80] or "(untitled)"


@router.post("/cases", response_model=CaseOut, status_code=status.HTTP_201_CREATED)
def create_case(
    body: CaseCreateIn, db: Session = Depends(get_db, scope="function"), user: User = Depends(require("case.create"))
) -> CaseOut:
    case = Case(
        title=make_title(body.text),
        requester_id=user.id,
        status=CaseStatus.new.value,
        type=CaseType.undetermined.value,
    )
    db.add(case)
    db.flush()
    msg = Message(case_id=case.id, author_type=AuthorType.user.value, author_id=user.id, body=body.text, meta={})
    db.add(msg)
    db.add(CaseWatcher(case_id=case.id, user_id=user.id))
    db.flush()
    db.refresh(case)
    audit.record(
        db,
        actor_type=AuthorType.user.value,
        actor_id=user.id,
        action="case.created",
        case_id=case.id,
        payload={"number": case.number, "title": case.title, "message_id": str(msg.id)},
    )
    events.publish(
        db, case.id, "message.created",
        {"id": str(msg.id), "author_type": msg.author_type, "author_id": str(user.id), "body": msg.body},
    )
    jobs.enqueue(
        db,
        "agent_turn",
        case_id=case.id,
        payload={"trigger": "message", "message_id": str(msg.id)},
        idempotency_key=str(msg.id),
    )
    return case_out(db, case)


@router.get("/cases", response_model=list[CaseOut])
def list_cases(
    status_: str | None = Query(default=None, alias="status"),
    type_: str | None = Query(default=None, alias="type"),
    scope: Literal["mine", "team", "all"] = "mine",
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db, scope="function"),
    user: User = Depends(current_user),
) -> list[CaseOut]:
    stmt = select(Case)
    if scope == "all":
        if not has_perm(user, "case.read.all"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "missing permission: case.read.all")
    elif scope == "team":
        if not (has_perm(user, "case.read.team") or has_perm(user, "case.read.all")):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "missing permission: case.read.team")
        team_users = select(User.id).where(User.team == user.team)
        stmt = stmt.where(Case.requester_id.in_(team_users))
    else:
        watched = select(CaseWatcher.case_id).where(CaseWatcher.user_id == user.id)
        stmt = stmt.where(or_(Case.requester_id == user.id, Case.id.in_(watched)))
    if status_:
        stmt = stmt.where(Case.status == status_)
    if type_:
        stmt = stmt.where(Case.type == type_)
    rows = db.execute(stmt.order_by(Case.updated_at.desc()).limit(limit)).scalars().all()
    return [case_out(db, c) for c in rows]


@router.get("/cases/{case_id}", response_model=CaseOut)
def get_case(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)) -> CaseOut:
    return case_out(db, get_case_or_404(db, case_id, user))


@router.post("/cases/{case_id}/watchers", response_model=WatcherOut)
def add_watcher(
    case_id: UUID, body: WatcherIn, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)
) -> WatcherOut:
    case = get_case_or_404(db, case_id, user)
    target = db.get(User, body.user_id)
    if target is None or not target.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    if db.get(CaseWatcher, (case.id, target.id)) is not None:
        return WatcherOut(case_id=case.id, user_id=target.id, added=False)
    db.add(CaseWatcher(case_id=case.id, user_id=target.id))
    db.flush()
    audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="case.watcher_added",
                 case_id=case.id, payload={"user_id": str(target.id)})
    return WatcherOut(case_id=case.id, user_id=target.id, added=True)
