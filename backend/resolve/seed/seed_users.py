"""Seed demo users from users.yaml (idempotent: existing users keep their password)."""

from __future__ import annotations

from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.core import audit
from resolve.core.enums import AuthorType, Role
from resolve.core.models import User
from resolve.core.security import hash_password
from resolve.core.settings import get_settings

USERS_FILE = Path(__file__).with_name("users.yaml")


def seed_users(db: Session, path: Path = USERS_FILE) -> list[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    password_hash = None
    created = []
    for u in data.get("users", []):
        Role(u["role"])
        user = db.execute(select(User).where(User.email == u["email"])).scalar_one_or_none()
        if user is None:
            password_hash = password_hash or hash_password(get_settings().seed_user_password)
            user = User(email=u["email"], password_hash=password_hash)
            db.add(user)
            created.append(u["email"])
        user.name = u["name"]
        user.role = u["role"]
        user.team = u.get("team")
        user.is_active = True
    db.flush()
    if created:
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="users.seeded",
                     payload={"created": created})
    return created
