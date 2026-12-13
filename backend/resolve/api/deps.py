"""Shared FastAPI dependencies: DB session, current user (Bearer JWT), SSE token auth."""

from __future__ import annotations

from collections.abc import Iterator
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from resolve.core.db import SessionLocal
from resolve.core.models import Case, User
from resolve.core.rbac import can_view_case
from resolve.core.security import InvalidToken, decode_token

bearer = HTTPBearer(auto_error=False)


def get_db() -> Iterator[Session]:
    """Request DB session. Always used as ``Depends(get_db, scope="function")`` so the commit happens
    before the response is sent: with the default ``request`` scope FastAPI runs the teardown after the
    response, and a client could read its own write before it was committed (TF-2)."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def user_from_token(db: Session, token: str | None) -> User:
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = decode_token(token)
        user_id = UUID(claims["sub"])
    except (InvalidToken, ValueError, KeyError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user inactive or unknown")
    return user


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db, scope="function")
) -> User:
    return user_from_token(db, creds.credentials if creds else None)


def sse_user(
    request: Request,
    token: str | None = Query(default=None),
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db, scope="function"),
) -> User:
    """EventSource cannot set headers, so SSE also accepts `?token=`."""
    return user_from_token(db, token or (creds.credentials if creds else None))


def get_case_or_404(db: Session, case_id: UUID, user: User) -> Case:
    case = db.get(Case, case_id)
    if case is None or not can_view_case(user, case):
        # 404 (not 403) so case existence is not leaked
        raise HTTPException(status.HTTP_404_NOT_FOUND, "case not found")
    return case
