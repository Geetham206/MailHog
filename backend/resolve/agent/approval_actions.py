"""Actions executed when an approval group completes (registered with approvals.register_approval_action).

Session 2 registers: config_change, runbook_action, fix_pr, classification_override, escalation.
Each action runs inside the `approval_decided` job's transaction and returns a small dict that is
passed to the resuming agent turn. Unknown subject types just resume the agent.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from resolve.agent.common import add_evidence, post_message, transition_if_allowed
from resolve.core import approvals, audit, events
from resolve.core.enums import ApprovalSubject, AuthorType, CaseStatus, CaseType, Env, EvidenceKind
from resolve.core.logging import get_logger
from resolve.core.models import Approval, Case, Classification, Escalation
from resolve.core.policy import ProductionWriteForbidden, assert_not_production

log = get_logger(__name__)


def group_comments(db: Session, group_id: UUID) -> list[dict]:
    rows = db.execute(select(Approval).where(Approval.group_id == group_id)).scalars()
    return [{"role": r.required_role, "status": r.status, "comment": r.comment,
             "approver_id": str(r.approver_id) if r.approver_id else None} for r in rows]


def _apply_config(db: Session, case: Case, group_id: UUID, change: dict) -> dict:
    from resolve.integrations.registry import get_adapters

    env = Env(change.get("env") or Env.staging.value)
    try:
        assert_not_production(env, f"config change {change.get('key')}")
        result = get_adapters().config.apply(change["key"], change.get("scope") or "global", change["new_value"],
                                             env=env, approval_group_id=group_id)
    except ProductionWriteForbidden as exc:
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="config.apply_refused",
                     case_id=case.id, payload={"group_id": str(group_id), "error": str(exc)})
        return {"applied": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - reported to the agent, which decides what to do
        log.exception("config apply failed")
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="config.apply_failed",
                     case_id=case.id, payload={"group_id": str(group_id), "error": str(exc)[:500], **change})
        return {"applied": False, "error": f"{exc.__class__.__name__}: {str(exc)[:500]}"}
    ev = add_evidence(db, case.id, kind=EvidenceKind.config,
                      summary=(f"Applied approved config change {change['key']} (scope {change.get('scope')}) "
                               f"= {change['new_value']!r} on {env.value}; previous value "
                               f"{change.get('old_value')!r}. Approval group {group_id}."),
                      payload={"change": change, "result": result, "approval_group_id": str(group_id)})
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="config.applied", case_id=case.id,
                 payload={"group_id": str(group_id), "evidence_id": str(ev.id), **change})
    return {"applied": True, "env": env.value, "evidence_id": str(ev.id), "result": result}


def config_change_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    if outcome != "approved":
        return {"applied": False, "rejected": True}
    return _apply_config(db, case, group_id, payload)


def runbook_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    if outcome != "approved":
        return {"applied": False, "rejected": True}
    change = payload.get("config_change")
    if not change:
        return {"applied": False, "note": "runbook action has no automatable step; perform it manually"}
    return {"runbook_id": payload.get("runbook_id"), **_apply_config(db, case, group_id, change)}


def fix_pr_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    comments = [c for c in group_comments(db, group_id) if c.get("comment")]
    if outcome == "approved":
        moved = transition_if_allowed(db, case, CaseStatus.in_delivery, actor_type=AuthorType.system.value,
                                      reason=f"fix PR approved by reviewer ({payload.get('pr_url')})")
        return {"pr_url": payload.get("pr_url"), "moved_to": CaseStatus.in_delivery.value if moved else None}
    text = "; ".join(c["comment"] for c in comments) or "rejected without comment"
    ev = add_evidence(db, case.id, kind=EvidenceKind.user, summary=f"PR review rejected: {text}"[:4000],
                      payload={"pr_url": payload.get("pr_url"), "attempt_id": payload.get("attempt_id"),
                               "comments": comments})
    moved = transition_if_allowed(db, case, CaseStatus.investigating, actor_type=AuthorType.system.value,
                                  reason="fix PR rejected by reviewer")
    return {"pr_url": payload.get("pr_url"), "review_comments": comments, "evidence_id": str(ev.id),
            "moved_to": CaseStatus.investigating.value if moved else None}


def classification_override_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    if outcome != "approved":
        return {"overridden": False}
    label = CaseType(payload["label"])
    version = (db.execute(select(func.max(Classification.version)).where(Classification.case_id == case.id))
               .scalar() or 0) + 1
    row = Classification(case_id=case.id, version=version, label=label.value, confidence=1.0,
                         rationale=payload.get("reason") or "approved override", evidence_ids=[], alternatives=[],
                         created_by="user",
                         created_by_user_id=UUID(payload["user_id"]) if payload.get("user_id") else None)
    db.add(row)
    case.type = label.value
    db.flush()
    events.publish(db, case.id, "classification.updated", {"version": version, "label": label.value,
                                                           "created_by": "user"})
    return {"overridden": True, "label": label.value, "version": version}


def escalation_action(db: Session, group_id: UUID, outcome: str, payload: dict, case: Case) -> dict:
    esc_id = payload.get("escalation_id")
    if outcome == "approved" and esc_id:
        esc = db.get(Escalation, UUID(esc_id))
        if esc is not None and esc.status == "open":
            esc.status = "acknowledged"
            db.flush()
        post_message(db, case, "The team has acknowledged the escalation and is taking it from here.",
                     author_type=AuthorType.system)
    return {"acknowledged": outcome == "approved"}


def register_all() -> None:
    approvals.register_approval_action(ApprovalSubject.config_change, config_change_action)
    approvals.register_approval_action(ApprovalSubject.runbook_action, runbook_action)
    approvals.register_approval_action(ApprovalSubject.fix_pr, fix_pr_action)
    approvals.register_approval_action(ApprovalSubject.classification_override, classification_override_action)
    approvals.register_approval_action(ApprovalSubject.escalation, escalation_action)
