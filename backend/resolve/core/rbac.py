"""RBAC permission matrix (CONTRACTS §8)."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException, status
from sqlalchemy import exists, select
from sqlalchemy.orm import object_session

from resolve.core.enums import Role
from resolve.core.models import Case, CaseWatcher, User

_ALL_ROLES = set(Role)

_BASE = {"case.create", "case.message", "case.read.own", "feedback.give"}

PERMISSIONS: dict[Role, set[str]] = {
    Role.requester: set(_BASE),
    Role.ops_manager: _BASE | {"case.read.team", "approval.decide"},
    Role.product_manager: _BASE
    | {
        "case.read.all",
        "classification.override",
        "prd.edit",
        "ticket.write",
        "approval.decide",
        "conflict.resolve",
        "knowledge.write",
        "metrics.read",
    },
    Role.engineer: _BASE
    | {
        "case.read.all",
        "classification.override",
        "ticket.write",
        "data.unmasked",
        "approval.decide",
        "knowledge.write",
        "metrics.read",
    },
    Role.eng_lead: _BASE
    | {
        "case.read.all",
        "classification.override",
        "ticket.write",
        "data.unmasked",
        "approval.decide",
        "conflict.resolve",
        "knowledge.write",
        "metrics.read",
        "audit.read.all",
    },
    Role.compliance_officer: _BASE | {"case.read.all", "approval.decide", "knowledge.write", "audit.read.all"},
    Role.admin: _BASE
    | {
        "case.read.team",
        "case.read.all",
        "classification.override",
        "prd.edit",
        "ticket.write",
        "data.unmasked",
        "approval.decide",
        "conflict.resolve",
        "knowledge.write",
        "audit.read.all",
        "audit.verify",
        "users.manage",
        "metrics.read",
    },
}


def _role_of(user: Any) -> Role | None:
    role = getattr(user, "role", None)
    try:
        return Role(role) if role is not None else None
    except ValueError:
        return None


def has_perm(user: Any, perm: str) -> bool:
    if user is None or not getattr(user, "is_active", True):
        return False
    role = _role_of(user)
    return role is not None and perm in PERMISSIONS.get(role, set())


def require(perm: str):
    """FastAPI dependency: the current user must hold `perm`. Returns the user."""
    from resolve.api.deps import current_user  # local import: api depends on core, not vice versa

    def _dep(user: User = Depends(current_user)) -> User:
        if not has_perm(user, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=f"missing permission: {perm}")
        return user

    return _dep


def can_decide_approval(user: Any, required_role: str) -> bool:
    if not has_perm(user, "approval.decide"):
        return False
    role = _role_of(user)
    return role == Role.admin or (role is not None and role.value == required_role)


def can_view_case(user: Any, case: Case) -> bool:
    if user is None or case is None:
        return False
    if has_perm(user, "case.read.all"):
        return True
    if case.requester_id == user.id:
        return True
    db = object_session(case) or object_session(user)
    if db is None:
        return False
    is_watcher = db.execute(
        select(exists().where(CaseWatcher.case_id == case.id, CaseWatcher.user_id == user.id))
    ).scalar()
    if is_watcher:
        return True
    if has_perm(user, "case.read.team") and user.team:
        requester_team = db.execute(select(User.team).where(User.id == case.requester_id)).scalar()
        if requester_team == user.team:
            return True
    # An approver must be able to see the case they are asked to decide on.
    if has_perm(user, "approval.decide"):
        from resolve.core.models import Approval

        return bool(
            db.execute(
                select(exists().where(Approval.case_id == case.id, Approval.required_role == str(user.role)))
            ).scalar()
        )
    return False
