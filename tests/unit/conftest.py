"""Layer 2 fixtures: real Postgres test DB (`resolve_test`), seeded users, case factory."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from resolve.core.db import SessionLocal
from resolve.core.enums import Role
from resolve.core.models import Case, CaseWatcher, Message, User
from resolve.core.security import hash_password


@pytest.fixture
def db():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


@pytest.fixture
def users(db) -> dict[str, User]:
    out = {}
    for role in Role:
        u = db.execute(select(User).where(User.role == role.value).order_by(User.email)).scalars().first()
        assert u is not None, f"seed user for {role} missing — run python -m tests.setup_test_db"
        out[role.value] = u
    return out


@pytest.fixture
def make_user(db):
    def _make(role: Role | str, team: str | None = None, active: bool = True) -> User:
        u = User(email=f"t-{uuid.uuid4().hex[:10]}@test.local", name=f"Test {role}", role=str(role), team=team,
                 password_hash=hash_password("x"), is_active=active)
        db.add(u)
        db.flush()
        return u

    return _make


@pytest.fixture
def make_case(db, users):
    def _make(status: str = "new", type: str = "undetermined", requester: User | None = None,
              title: str = "test case", text: str | None = None) -> Case:
        req = requester or users["requester"]
        c = Case(title=title, requester_id=req.id, status=status, type=type)
        db.add(c)
        db.flush()
        db.add(CaseWatcher(case_id=c.id, user_id=req.id))
        if text:
            db.add(Message(case_id=c.id, author_type="user", author_id=req.id, body=text))
        db.flush()
        return c

    return _make
