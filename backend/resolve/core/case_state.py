"""Case lifecycle guardrails (CONTRACTS §6). The agent chooses transitions; this refuses illegal ones."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from resolve.core import audit, events
from resolve.core.enums import ApprovalStatus, CaseStatus, EvidenceKind
from resolve.core.enums import ValidationResult as VR
from resolve.core.models import Approval, Case, Evidence, Validation

S = CaseStatus

ALLOWED: dict[CaseStatus, set[CaseStatus]] = {
    S.new: {S.gathering},
    S.gathering: {S.triaged, S.waiting_on_requester, S.closed},
    S.triaged: {S.gathering, S.investigating, S.prd_drafting, S.awaiting_approval, S.escalated, S.resolved, S.closed},
    S.investigating: {
        S.gathering, S.triaged, S.fixing, S.awaiting_approval, S.escalated, S.waiting_on_requester, S.resolved,
    },
    S.fixing: {S.investigating, S.awaiting_approval, S.escalated, S.in_delivery},
    S.awaiting_approval: {
        S.gathering, S.investigating, S.fixing, S.prd_drafting, S.prd_review, S.in_delivery, S.escalated,
        S.resolved, S.closed,
    },
    S.prd_drafting: {S.gathering, S.prd_review, S.waiting_on_requester},
    S.prd_review: {S.prd_drafting, S.awaiting_approval, S.in_delivery},
    S.in_delivery: {S.validating, S.escalated, S.investigating},
    S.waiting_on_requester: {S.gathering, S.investigating, S.prd_drafting, S.closed},
    S.escalated: {S.investigating, S.in_delivery, S.resolved, S.closed},
    S.validating: {S.resolved, S.reopened},
    S.resolved: {S.closed, S.reopened},
    S.closed: {S.reopened},
    S.reopened: {S.gathering, S.investigating, S.prd_drafting},
}

# Sources whose transition to `resolved` needs validation/supporting evidence (the † marker).
RESOLVED_GUARDED_FROM = {S.triaged, S.investigating, S.awaiting_approval, S.escalated}
# Sources whose transition to `closed` must be duplicate / abandoned (the * marker).
CLOSED_RESTRICTED_FROM = {S.gathering, S.triaged, S.awaiting_approval, S.waiting_on_requester, S.escalated}


class IllegalTransition(Exception):
    pass


def _is_abandoned(reason: str) -> bool:
    r = (reason or "").lower()
    return "abandoned" in r or "follow-ups exhausted" in r or "follow_ups_exhausted" in r


def _check_guards(db: Session, case: Case, frm: CaseStatus, to: CaseStatus, reason: str) -> None:
    if to == S.closed:
        is_duplicate = case.duplicate_of_id is not None
        if frm in CLOSED_RESTRICTED_FROM and not (is_duplicate or _is_abandoned(reason)):
            raise IllegalTransition(
                f"{frm} → closed is only allowed for duplicates or abandoned cases (follow-ups exhausted)"
            )
        if not is_duplicate:
            pending = db.execute(
                select(exists().where(Approval.case_id == case.id, Approval.status == ApprovalStatus.pending.value))
            ).scalar()
            if pending:
                raise IllegalTransition("cannot close a case while approvals are pending")
    if to == S.resolved and frm in RESOLVED_GUARDED_FROM:
        has_pass = db.execute(
            select(exists().where(Validation.case_id == case.id, Validation.result == VR.passed.value))
        ).scalar()
        has_support = db.execute(
            select(
                exists().where(
                    Evidence.case_id == case.id,
                    Evidence.kind.in_([EvidenceKind.knowledge.value, EvidenceKind.config.value]),
                )
            )
        ).scalar()
        if not (has_pass or has_support):
            raise IllegalTransition(
                "resolved requires a passing validation or knowledge/config evidence supporting the resolution"
            )


def can_transition(frm: CaseStatus | str, to: CaseStatus | str) -> bool:
    return CaseStatus(to) in ALLOWED.get(CaseStatus(frm), set())


def transition(
    db: Session,
    case: Case,
    to: CaseStatus,
    *,
    actor_type: str,
    actor_id: UUID | None = None,
    reason: str,
) -> None:
    frm = CaseStatus(case.status)
    to = CaseStatus(to)
    if to not in ALLOWED.get(frm, set()):
        raise IllegalTransition(f"illegal case transition {frm} → {to}")
    _check_guards(db, case, frm, to, reason)

    case.status = to.value
    if to == S.closed:
        case.closed_at = datetime.now(UTC)
    elif to == S.reopened:
        case.closed_at = None
    db.flush()
    payload = {"from": frm.value, "to": to.value, "reason": reason}
    audit.record(
        db, actor_type=str(actor_type), actor_id=actor_id, action="case.status_changed", case_id=case.id, payload=payload
    )
    events.publish(db, case.id, "status.changed", payload)
