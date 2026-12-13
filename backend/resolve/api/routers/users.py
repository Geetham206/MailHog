"""GET /users — non-requester users (for routing, watchers, approvals)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_db
from resolve.api.schemas import UserOut
from resolve.core.enums import Role
from resolve.core.models import User

router = APIRouter(tags=["users"])


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db, scope="function"), _user: User = Depends(current_user)) -> list[UserOut]:
    rows = db.execute(
        select(User).where(User.role != Role.requester.value, User.is_active.is_(True)).order_by(User.name)
    ).scalars()
    return [UserOut.model_validate(u) for u in rows]
