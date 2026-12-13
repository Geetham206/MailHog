"""Approval actions for PRD subjects (registered with approvals.register_approval_action, CONTRACTS §5).

Session 3 registers: `prd_version`, `decision`, `conflict_resolution`. The S2 `approval_decided` handler
runs the action inside its transaction, then resumes the agent with the returned dict as `action_result`.
`register_all()` is called from `resolve/worker/handlers/pm.py` so it loads at worker start.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.agent.common import notify_users, post_message
from resolve.core import approvals, audit
from resolve.core.enums import ApprovalSubject, AuthorType, PrdStatus
from resolve.core.logging import get_logger
from resolve.core.models import Approval, Case, Decision, Prd
from resolve.pm import conflicts, decisions
from resolve.pm import prd as prdmod

log = get_logger(__name__)


def _comments(db: Session, group_id: UUID) -> list[dict]:
    return [{"role": r.required_role, "status": r.status, "comment": r.comment}
            for r in db.execute(select(Approval).where(Approval.group_id == group_id)).scalars()]


def prd_version_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    prd = db.get(Prd, UUID(payload["prd_id"]))
    if prd is None:
        return {"error": "PRD not found"}
    version = int(payload["version"])
    if outcome != "approved":
        if prd.status == PrdStatus.in_review.value and prd.current_version == version:
            prd.status = PrdStatus.draft.value
            db.flush()
        post_message(db, case, f"The PRD v{version} approval was rejected. Comments: "
                     + ("; ".join(c["comment"] for c in _comments(db, group_id) if c["comment"]) or "none")
                     + ". I'll revise it.", author_type=AuthorType.system)
        return {"approved": False, "version": version, "comments": _comments(db, group_id)}
    prd.approved_version = version
    approved = prdmod.get_version(db, prd.id, version)
    # Versions created after the request that only re-render (same content) do not make it stale.
    stale = prdmod.current_content(db, prd) != prdmod.normalize(approved.content if approved else None)
    prd.status = PrdStatus.draft.value if stale else PrdStatus.approved.value
    db.flush()
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="prd.approved", case_id=case.id,
                 payload={"prd_id": str(prd.id), "version": version, "group_id": str(group_id),
                          "newer_draft_exists": stale})
    try:  # F-3: index the approved PRD + decision log (authority 80)
        from resolve.knowledge.resolution_records import ingest_approved_prd

        ingest_approved_prd(db, prd, version)
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - knowledge indexing must not undo the approval
        log.exception("approved PRD ingestion failed")
    post_message(db, case, f"PRD v{version} is approved. Next: I'll break it into tickets for delivery.",
                 author_type=AuthorType.system)
    return {"approved": True, "version": version, "newer_draft_exists": stale}


def decision_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    d = db.get(Decision, UUID(payload["decision_id"]))
    if d is None:
        return {"error": "decision not found"}
    if outcome != "approved":
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="decision.rejected",
                     case_id=case.id, payload={"decision": d.code, "group_id": str(group_id)})
        return {"agreed": False, "decision": d.code, "comments": _comments(db, group_id)}
    try:
        decisions.agree(db, d.id, group_id)
    except decisions.DecisionError as exc:
        return {"agreed": False, "decision": d.code, "error": str(exc)}
    prd = db.get(Prd, d.prd_id)
    prdmod.rerender_current(db, prd, f"Decision {d.code} agreed")
    return {"agreed": True, "decision": d.code, "statement": d.statement}


def conflict_resolution_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    if outcome != "approved":
        return {"resolved": False, "comments": _comments(db, group_id)}
    try:
        if payload.get("conflict_id"):
            return {"resolved": True, **conflicts.resolve(
                db, UUID(payload["conflict_id"]), payload.get("option") or "a", payload.get("rationale") or "",
                None, approval_group_id=group_id, new_statement=payload.get("new_statement"))}
        # A decision change requested without a conflict (e.g. a PM revisiting an agreed decision).
        old = db.get(Decision, UUID(payload["decision_id"]))
        new = decisions.supersede(db, old.id, payload["new_statement"], group_id, section=old.section)
        prd = db.get(Prd, old.prd_id)
        patch = payload.get("prd_patch") or {}
        if patch:
            v = prdmod.new_version(db, prd.id, patch, f"{old.code} superseded by {new.code}", None,
                                   author_type=AuthorType.system.value, allow_codes={new.code})
        else:
            v = prdmod.rerender_current(db, prd, f"{old.code} superseded by {new.code}")
        notify_users(db, list(dict.fromkeys(list(old.agreed_by or []) + list(new.agreed_by or []))),
                     title=f"Decision {old.code} superseded by {new.code} on CASE-{case.number}",
                     body=f"{new.code}: {new.statement}\nRationale: {payload.get('rationale')}", case_id=case.id)
        return {"resolved": True, "previous_decision": old.code, "decision": new.code, "prd_version": v.version}
    except (conflicts.ConflictError, decisions.DecisionError, prdmod.PrdError) as exc:
        log.warning("conflict resolution action failed", extra={"error": str(exc)})
        return {"resolved": False, "error": str(exc)}


def register_all() -> None:
    approvals.register_approval_action(ApprovalSubject.prd_version, prd_version_action)
    approvals.register_approval_action(ApprovalSubject.decision, decision_action)
    approvals.register_approval_action(ApprovalSubject.conflict_resolution, conflict_resolution_action)
