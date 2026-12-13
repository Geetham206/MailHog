"""POST /auth/login, GET /me."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_db
from resolve.api.schemas import LoginIn, LoginOut, UserOut
from resolve.core import audit
from resolve.core.enums import AuthorType
from resolve.core.models import User
from resolve.core.security import create_access_token, verify_password

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=LoginOut)
def login(body: LoginIn, db: Session = Depends(get_db, scope="function")) -> LoginOut:
    user = db.execute(select(User).where(func.lower(User.email) == body.email.strip().lower())).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="auth.login", payload={"email": user.email})
    return LoginOut(access_token=create_access_token(user.id, user.role), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> UserOut:
    return UserOut.model_validate(user)
