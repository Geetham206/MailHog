"""Human-in-the-loop approvals (CONTRACTS §5).

One approval row per required role; rows of one request share `group_id`.
A group is approved when every row is approved, rejected as soon as any row is rejected
(or expires). On completion `approval_decided` is enqueued; the S2 handler runs the action
registered with `register_approval_action` for the subject type.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.core import audit, events, jobs
from resolve.core.enums import ApprovalStatus, ApprovalSubject, AuthorType, Role
from resolve.core.logging import get_logger
from resolve.core.models import Approval, Case, Notification, User
from resolve.core.rbac import can_decide_approval

log = get_logger(__name__)

ApprovalAction = Callable[[Session, UUID, str, dict, Case], None]
_ACTIONS: dict[str, ApprovalAction] = {}


class ApprovalError(Exception):
    pass


class ApprovalForbidden(ApprovalError):
    pass


def register_approval_action(subject_type: ApprovalSubject, fn: ApprovalAction) -> None:
    """fn(db, group_id, outcome, payload, case) -> None."""
    _ACTIONS[ApprovalSubject(subject_type).value] = fn


def get_approval_action(subject_type: ApprovalSubject | str) -> ApprovalAction | None:
    return _ACTIONS.get(str(subject_type))


def registered_approval_actions() -> dict[str, ApprovalAction]:
    return dict(_ACTIONS)


def _notify_role(db: Session, role: Role, *, case_id: UUID, title: str, body: str) -> None:
    users = db.execute(select(User).where(User.role == role.value, User.is_active.is_(True))).scalars().all()
    notifier = None
    try:
        from resolve.integrations.registry import get_adapters

        notifier = get_adapters().notifier
    except Exception:  # noqa: BLE001 - registry optional at this layer
        notifier = None
    for u in users:
        if notifier is not None:
            notifier.notify(u.id, title, body, case_id=case_id, email=True, db=db)
        else:
            n = Notification(user_id=u.id, case_id=case_id, title=title, body=body, channel="in_app")
            db.add(n)
            db.flush()
            events.publish(
                db, case_id, "notification.created", {"notification_id": str(n.id), "user_id": str(u.id), "title": title}
            )


def request_approval(
    db: Session,
    *,
    case_id: UUID,
    subject_type: ApprovalSubject | str,
    subject_id: UUID | None,
    payload: dict,
    required_roles: list[Role],
    due_in_hours: int = 24,
) -> UUID:
    subject = ApprovalSubject(subject_type)
    roles: list[Role] = []
    for r in required_roles or []:
        r = Role(r)
        if r not in roles:
            roles.append(r)
    if not roles:
        raise ApprovalError("at least one required role is needed")

    group_id = uuid.uuid4()
    due_at = datetime.now(UTC) + timedelta(hours=due_in_hours)
    rows = []
    for role in roles:
        row = Approval(
            group_id=group_id,
            case_id=case_id,
            subject_type=subject.value,
            subject_id=subject_id,
            payload=payload or {},
            required_role=role.value,
            status=ApprovalStatus.pending.value,
            due_at=due_at,
        )
        db.add(row)
        rows.append(row)
    db.flush()

    data = {
        "group_id": str(group_id),
        "subject_type": subject.value,
        "subject_id": str(subject_id) if subject_id else None,
        "required_roles": [r.value for r in roles],
        "approval_ids": [str(r.id) for r in rows],
        "due_at": due_at.isoformat(),
        "summary": str((payload or {}).get("summary") or (payload or {}).get("title") or "")[:300],
    }
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.requested",
                 case_id=case_id, payload={**data, "payload": payload or {}})
    events.publish(db, case_id, "approval.requested", data)

    case = db.get(Case, case_id)
    label = f"CASE-{case.number}" if case else str(case_id)
    title = f"Approval needed: {subject.value.replace('_', ' ')} on {label}"
    body = data["summary"] or f"A {subject.value} on {label} needs your decision by {due_at:%Y-%m-%d %H:%M} UTC."
    for role in roles:
        _notify_role(db, role, case_id=case_id, title=title, body=body)
    return group_id


def group_outcome(db: Session, group_id: UUID) -> Literal["pending", "approved", "rejected"]:
    statuses = db.execute(select(Approval.status).where(Approval.group_id == group_id)).scalars().all()
    if not statuses:
        return "pending"
    if any(s in (ApprovalStatus.rejected.value, ApprovalStatus.expired.value) for s in statuses):
        return "rejected"
    active = [s for s in statuses if s != ApprovalStatus.cancelled.value]
    if active and all(s == ApprovalStatus.approved.value for s in active):
        return "approved"
    return "pending"


def decide(
    db: Session,
    approval_id: UUID,
    approver: User,
    decision: Literal["approve", "reject"],
    comment: str | None,
) -> None:
    if decision not in ("approve", "reject"):
        raise ApprovalError("decision must be 'approve' or 'reject'")
    row = db.execute(select(Approval).where(Approval.id == approval_id).with_for_update()).scalar_one_or_none()
    if row is None:
        raise ApprovalError("approval not found")
    if row.status != ApprovalStatus.pending.value:
        raise ApprovalError(f"approval is already {row.status}")
    if not can_decide_approval(approver, row.required_role):
        raise ApprovalForbidden(f"only role {row.required_role} (or admin) can decide this approval")

    row.status = ApprovalStatus.approved.value if decision == "approve" else ApprovalStatus.rejected.value
    row.approver_id = approver.id
    row.comment = comment
    row.decided_at = datetime.now(UTC)
    db.flush()

    data = {
        "approval_id": str(row.id),
        "group_id": str(row.group_id),
        "subject_type": row.subject_type,
        "required_role": row.required_role,
        "decision": row.status,
        "approver_id": str(approver.id),
        "comment": comment,
    }
    audit.record(db, actor_type=AuthorType.user.value, actor_id=approver.id, action="approval.decided",
                 case_id=row.case_id, payload=data)

    outcome = group_outcome(db, row.group_id)
    if outcome == "rejected":
        # Any rejection completes the group: withdraw the remaining pending rows.
        for other in db.execute(
            select(Approval).where(Approval.group_id == row.group_id, Approval.status == ApprovalStatus.pending.value)
        ).scalars():
            other.status = ApprovalStatus.cancelled.value
            other.decided_at = datetime.now(UTC)
        db.flush()
    events.publish(db, row.case_id, "approval.decided", {**data, "group_outcome": outcome})

    if outcome != "pending":
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.group_completed",
                     case_id=row.case_id, payload={"group_id": str(row.group_id), "outcome": outcome})
        jobs.enqueue(
            db,
            "approval_decided",
            case_id=row.case_id,
            payload={"group_id": str(row.group_id), "outcome": outcome},
            idempotency_key=f"approval_decided:{row.group_id}",
        )
