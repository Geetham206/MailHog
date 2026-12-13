"""Follow-up scheduling (E-3, E-4): routed by role/user, escalating cadence, quiet hours via the notifier.

A follow-up row targets one user. `kind` is a FollowUpKind. The sweep (`ownership.sweeps`) sends due ones
with an escalating cadence: attempt 1 reminder → attempt 2 nudge → attempt 3 escalated to the target's
manager role. Follow-ups attached to a blocking open question hand the case back to the agent after
`MAX_ATTEMPTS` unanswered attempts.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.core import audit
from resolve.core.enums import AuthorType, FollowUpKind, FollowUpStatus, Role
from resolve.core.models import FollowUp, User

MAX_ATTEMPTS = 3
# Hours between attempts: reminder → nudge → manager escalation.
CADENCE_HOURS = (24, 24, 48)
MANAGER_ROLE = {
    Role.requester.value: Role.ops_manager, Role.ops_manager.value: Role.admin,
    Role.product_manager.value: Role.admin, Role.engineer.value: Role.eng_lead, Role.eng_lead.value: Role.admin,
    Role.compliance_officer.value: Role.admin, Role.admin.value: Role.admin,
}
# Marker inside `reason` linking a follow-up to an open question (no extra column needed).
QUESTION_TAG = "[question:"


def first_user_with_role(db: Session, role: Role | str) -> User | None:
    return db.execute(select(User).where(User.role == str(Role(role)), User.is_active.is_(True))
                      .order_by(User.email).limit(1)).scalar_one_or_none()


def question_id_of(f: FollowUp) -> UUID | None:
    r = f.reason or ""
    if QUESTION_TAG not in r:
        return None
    try:
        return UUID(r.split(QUESTION_TAG, 1)[1].split("]", 1)[0])
    except ValueError:
        return None


def schedule(db: Session, *, case_id: UUID, target_user_id: UUID | None = None, role: Role | str | None = None,
             kind: FollowUpKind | str, reason: str, at: datetime | None = None, question_id: UUID | None = None,
             actor_type: str = AuthorType.agent.value) -> FollowUp:
    if target_user_id is None:
        if role is None:
            raise ValueError("a follow-up needs a target user or role")
        u = first_user_with_role(db, role)
        if u is None:
            raise ValueError(f"nobody has role {role}")
        target_user_id = u.id
    kind = FollowUpKind(kind)
    if question_id is not None:
        reason = f"{reason} {QUESTION_TAG}{question_id}]"
    existing = db.execute(select(FollowUp).where(
        FollowUp.case_id == case_id, FollowUp.target_user_id == target_user_id, FollowUp.kind == kind.value,
        FollowUp.reason == reason, FollowUp.status == FollowUpStatus.scheduled.value)).scalar_one_or_none()
    if existing is not None:
        return existing
    f = FollowUp(case_id=case_id, target_user_id=target_user_id, kind=kind.value, reason=reason[:2000],
                 next_run_at=at or datetime.now(UTC) + timedelta(hours=CADENCE_HOURS[0]), attempts=0,
                 status=FollowUpStatus.scheduled.value)
    db.add(f)
    db.flush()
    audit.record(db, actor_type=actor_type, actor_id=None, action="followup.scheduled", case_id=case_id,
                 payload={"follow_up_id": str(f.id), "target_user_id": str(target_user_id), "kind": kind.value,
                          "reason": reason[:500], "next_run_at": f.next_run_at.isoformat()})
    return f


def cancel_for_question(db: Session, question_id: UUID) -> int:
    n = 0
    for f in db.execute(select(FollowUp).where(FollowUp.status == FollowUpStatus.scheduled.value,
                                               FollowUp.reason.contains(f"{QUESTION_TAG}{question_id}]"))).scalars():
        f.status = FollowUpStatus.done.value
        n += 1
    db.flush()
    return n


def follow_up_dict(db: Session, f: FollowUp) -> dict:
    u = db.get(User, f.target_user_id)
    return {"id": str(f.id), "case_id": str(f.case_id), "target_user_id": str(f.target_user_id),
            "target": f"{u.name} ({u.role})" if u else None, "kind": f.kind, "reason": f.reason,
            "next_run_at": f.next_run_at.isoformat(), "attempts": f.attempts, "status": f.status,
            "created_at": f.created_at.isoformat() if f.created_at else None}
