"""Decision lifecycle (D-12): proposed → agreed → contested → superseded.

- `agree` needs an **approved** approval group (safety invariant §0.5-2: the AI never marks a decision
  agreed without approval).
- `supersede` creates a new `agreed` decision and marks the old one `superseded`, linking both ways. The
  old row is never deleted and only its status / link fields change.
- Every function audits `decision.*` and publishes `prd.updated`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from resolve.core import approvals, audit, events
from resolve.core.enums import ApprovalStatus, AuthorType, DecisionStatus
from resolve.core.models import Approval, Decision, Prd, User
from resolve.core.rbac import has_perm
from resolve.pm.prd import PrdError, _code_num

S = DecisionStatus


class DecisionError(PrdError):
    pass


def _lock(db: Session, prd_id: UUID) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(7004, hashtext(:k))"), {"k": str(prd_id)})


def _next_code(db: Session, prd_id: UUID) -> str:
    codes = db.execute(select(Decision.code).where(Decision.prd_id == prd_id)).scalars().all()
    return f"D-{max((_code_num(c) for c in codes), default=0) + 1}"


def _event(db: Session, d: Decision, action: str, actor_type: str, actor_id: UUID | None, **extra) -> None:
    prd = db.get(Prd, d.prd_id)
    payload = {"prd_id": str(d.prd_id), "decision_id": str(d.id), "code": d.code, "status": d.status,
               "section": d.section, "statement": d.statement[:1000], **extra}
    audit.record(db, actor_type=actor_type, actor_id=actor_id, action=f"decision.{action}",
                 case_id=prd.case_id if prd else None, payload=payload)
    if prd is not None:
        events.publish(db, prd.case_id, "prd.updated", {"prd_id": str(prd.id), "version": prd.current_version,
                                                        "change": f"decision.{action}", "decision": d.code,
                                                        "decision_status": d.status})


def get_by_code(db: Session, prd_id: UUID, code: str) -> Decision | None:
    return db.execute(select(Decision).where(Decision.prd_id == prd_id, Decision.code == code.strip().upper())
                      ).scalar_one_or_none()


def resolve_ref(db: Session, prd_id: UUID, ref: str | UUID) -> Decision:
    """Accept a decision id or a code like D-3."""
    s = str(ref).strip()
    d = None
    try:
        d = db.get(Decision, UUID(s))
    except ValueError:
        d = get_by_code(db, prd_id, s)
    if d is None or d.prd_id != prd_id:
        raise DecisionError(f"decision {s} not found on this PRD")
    return d


def _approved_group(db: Session, group_id: UUID | None) -> list[Approval]:
    if group_id is None:
        raise DecisionError("an approval group is required")
    if approvals.group_outcome(db, group_id) != "approved":
        raise DecisionError(f"approval group {group_id} is not approved")
    return list(db.execute(select(Approval).where(Approval.group_id == group_id,
                                                  Approval.status == ApprovalStatus.approved.value)).scalars())


def propose(db: Session, prd_id: UUID, section: str | None, statement: str, proposed_by: UUID | None, *,
            actor_type: str = AuthorType.agent.value) -> Decision:
    if not statement or not statement.strip():
        raise DecisionError("a decision needs a statement")
    _lock(db, prd_id)
    d = Decision(prd_id=prd_id, code=_next_code(db, prd_id), section=(section or None), statement=statement.strip(),
                 status=S.proposed.value, proposed_by_user_id=proposed_by, agreed_by=[])
    db.add(d)
    db.flush()
    _event(db, d, "proposed", actor_type, proposed_by if actor_type == AuthorType.user.value else None)
    return d


def agree(db: Session, decision_id: UUID, approval_group_id: UUID) -> Decision:
    d = db.get(Decision, decision_id)
    if d is None:
        raise DecisionError("decision not found")
    if d.status != S.proposed.value:
        raise DecisionError(f"only proposed decisions can be agreed ({d.code} is {d.status})")
    rows = _approved_group(db, approval_group_id)
    d.status = S.agreed.value
    d.agreed_by = [r.approver_id for r in rows if r.approver_id]
    d.agreed_at = max((r.decided_at for r in rows if r.decided_at), default=datetime.now(UTC))
    d.approval_id = rows[0].id if rows else None
    db.flush()
    _event(db, d, "agreed", AuthorType.system.value, None, approval_group_id=str(approval_group_id),
           agreed_by=[str(u) for u in d.agreed_by])
    return d


def contest(db: Session, decision_id: UUID, conflict_id: UUID, *, actor_type: str = AuthorType.system.value,
            actor_id: UUID | None = None) -> Decision:
    d = db.get(Decision, decision_id)
    if d is None:
        raise DecisionError("decision not found")
    if d.status not in (S.agreed.value, S.proposed.value, S.contested.value):
        raise DecisionError(f"{d.code} is {d.status} and cannot be contested")
    previous = d.status
    d.status = S.contested.value
    db.flush()
    _event(db, d, "contested", actor_type, actor_id, conflict_id=str(conflict_id), previous_status=previous)
    return d


def reaffirm(db: Session, decision_id: UUID, *, conflict_id: UUID | None, resolver_id: UUID | None,
             previous_status: str = S.agreed.value) -> Decision:
    """Conflict resolved in favour of the existing decision: contested → its status before the conflict."""
    d = db.get(Decision, decision_id)
    if d is None:
        raise DecisionError("decision not found")
    if d.status != S.contested.value:
        raise DecisionError(f"{d.code} is not contested")
    d.status = previous_status if previous_status in (S.agreed.value, S.proposed.value) else S.agreed.value
    db.flush()
    _event(db, d, "reaffirmed", AuthorType.user.value if resolver_id else AuthorType.system.value, resolver_id,
           conflict_id=str(conflict_id) if conflict_id else None)
    return d


def supersede(db: Session, old_id: UUID, new_statement: str, approval_group_id: UUID | None = None, *,
              authorized_by: User | None = None, section: str | None = None,
              proposed_by: UUID | None = None) -> Decision:
    """New `agreed` decision replacing `old_id`. Needs an approved group, or a user with conflict.resolve."""
    old = db.get(Decision, old_id)
    if old is None:
        raise DecisionError("decision not found")
    if old.status == S.superseded.value:
        raise DecisionError(f"{old.code} is already superseded")
    agreed_by: list[UUID] = []
    approval_id = None
    if approval_group_id is not None:
        rows = _approved_group(db, approval_group_id)
        agreed_by = [r.approver_id for r in rows if r.approver_id]
        approval_id = rows[0].id if rows else None
    elif authorized_by is not None and has_perm(authorized_by, "conflict.resolve"):
        agreed_by = [authorized_by.id]
    else:
        raise DecisionError("superseding a decision needs an approved group or the conflict.resolve permission")
    _lock(db, old.prd_id)
    new = Decision(prd_id=old.prd_id, code=_next_code(db, old.prd_id), section=section or old.section,
                   statement=new_statement.strip(), status=S.agreed.value,
                   proposed_by_user_id=proposed_by, agreed_by=agreed_by, agreed_at=datetime.now(UTC),
                   approval_id=approval_id, supersedes_id=old.id)
    db.add(new)
    db.flush()
    old.status = S.superseded.value
    old.superseded_by_id = new.id
    db.flush()
    actor_type = AuthorType.user.value if authorized_by else AuthorType.system.value
    actor_id = authorized_by.id if authorized_by else None
    _event(db, old, "superseded", actor_type, actor_id, superseded_by=new.code)
    _event(db, new, "agreed", actor_type, actor_id, supersedes=old.code,
           approval_group_id=str(approval_group_id) if approval_group_id else None,
           agreed_by=[str(u) for u in agreed_by])
    return new


def decision_dict(db: Session, d: Decision) -> dict:
    def name(uid):
        u = db.get(User, uid) if uid else None
        return u.name if u else None

    code_of = {}
    for rid in (d.supersedes_id, d.superseded_by_id):
        if rid:
            other = db.get(Decision, rid)
            code_of[rid] = other.code if other else None
    return {"id": str(d.id), "prd_id": str(d.prd_id), "code": d.code, "section": d.section,
            "statement": d.statement, "status": d.status,
            "proposed_by_user_id": str(d.proposed_by_user_id) if d.proposed_by_user_id else None,
            "proposed_by": name(d.proposed_by_user_id),
            "agreed_by": [str(u) for u in d.agreed_by or []], "agreed_by_names": [name(u) for u in d.agreed_by or []],
            "agreed_at": d.agreed_at.isoformat() if d.agreed_at else None,
            "approval_id": str(d.approval_id) if d.approval_id else None,
            "supersedes": code_of.get(d.supersedes_id), "superseded_by": code_of.get(d.superseded_by_id),
            "created_at": d.created_at.isoformat() if d.created_at else None}
