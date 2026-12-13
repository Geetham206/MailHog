"""Small shared helpers used by agent tools, the orchestrator and approval actions."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.core import audit, case_state, events
from resolve.core.enums import AuthorType, CaseStatus, EvidenceKind, Role
from resolve.core.logging import get_logger
from resolve.core.models import Case, CaseWatcher, Evidence, Message, Notification, User

log = get_logger(__name__)


def post_message(db: Session, case: Case, body: str, *, author_type: AuthorType = AuthorType.agent,
                 meta: dict | None = None) -> Message:
    msg = Message(case_id=case.id, author_type=author_type.value, author_id=None, body=body, meta=meta or {})
    db.add(msg)
    db.flush()
    events.publish(db, case.id, "message.created",
                   {"id": str(msg.id), "author_type": msg.author_type, "body": body, "meta": meta or {}})
    return msg


def notify_users(db: Session, user_ids: list[UUID], *, title: str, body: str, case_id: UUID | None,
                 email: bool = False) -> int:
    notifier = None
    try:
        from resolve.integrations.registry import get_adapters

        notifier = get_adapters().notifier
    except Exception:  # noqa: BLE001
        notifier = None
    sent = 0
    for uid in dict.fromkeys(user_ids):
        if notifier is not None:
            notifier.notify(uid, title, body, case_id=case_id, email=email, db=db)
        else:
            n = Notification(user_id=uid, case_id=case_id, title=title[:300], body=body[:4000],
                             channel="email" if email else "in_app")
            db.add(n)
            db.flush()
            if case_id:
                events.publish(db, case_id, "notification.created",
                               {"notification_id": str(n.id), "user_id": str(uid), "title": title[:300]})
        sent += 1
    return sent


def users_with_role(db: Session, role: Role | str) -> list[User]:
    return list(db.execute(select(User).where(User.role == str(role), User.is_active.is_(True))).scalars())


def notify_role(db: Session, role: Role | str, *, title: str, body: str, case_id: UUID | None,
                email: bool = True) -> int:
    return notify_users(db, [u.id for u in users_with_role(db, role)], title=title, body=body, case_id=case_id,
                        email=email)


def watchers(db: Session, case: Case) -> list[UUID]:
    ids = list(db.execute(select(CaseWatcher.user_id).where(CaseWatcher.case_id == case.id)).scalars())
    if case.requester_id not in ids:
        ids.insert(0, case.requester_id)
    return ids


def add_evidence(db: Session, case_id: UUID, *, kind: EvidenceKind | str, summary: str, payload: dict | None = None,
                 hypothesis_id: UUID | None = None, tool_call_id: UUID | None = None) -> Evidence:
    ev = Evidence(case_id=case_id, kind=str(EvidenceKind(kind)), summary=summary[:4000], payload=payload or {},
                  hypothesis_id=hypothesis_id, tool_call_id=tool_call_id)
    db.add(ev)
    db.flush()
    events.publish(db, case_id, "investigation.updated", {"evidence_id": str(ev.id), "kind": ev.kind,
                                                          "summary": summary[:300]})
    return ev


# Intermediate statuses a system path may pass through (never resolved/closed/reopened: those carry guards
# and meaning of their own).
_PASS_THROUGH = {CaseStatus.gathering, CaseStatus.triaged, CaseStatus.investigating}


def transition_path(frm: CaseStatus | str, to: CaseStatus) -> list[CaseStatus] | None:
    """Shortest legal path frm → to whose intermediate hops are in _PASS_THROUGH (None if there is none)."""
    from collections import deque

    start = CaseStatus(frm)
    seen = {start}
    queue = deque([(start, [])])
    while queue:
        cur, path = queue.popleft()
        for nxt in sorted(case_state.ALLOWED.get(cur, set()), key=lambda s: s.value):
            if nxt == to:
                return [*path, nxt]
            if nxt in _PASS_THROUGH and nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, [*path, nxt]))
    return None


def transition_via(db: Session, case: Case, to: CaseStatus, *, actor_type: str, reason: str,
                   actor_id: UUID | None = None) -> bool:
    """Like transition_if_allowed, but when there is no direct edge (e.g. gathering → escalated) it walks the
    shortest legal path through gathering/triaged/investigating, each hop audited by case_state (TF-4)."""
    if case.status == to.value or case_state.can_transition(case.status, to):
        return transition_if_allowed(db, case, to, actor_type=actor_type, reason=reason, actor_id=actor_id)
    path = transition_path(case.status, to)
    if not path:
        return transition_if_allowed(db, case, to, actor_type=actor_type, reason=reason, actor_id=actor_id)
    for hop in path:
        hop_reason = reason if hop == to else f"{reason} (via {hop.value})"
        if not transition_if_allowed(db, case, hop, actor_type=actor_type, reason=hop_reason, actor_id=actor_id):
            return False
    return True


def transition_if_allowed(db: Session, case: Case, to: CaseStatus, *, actor_type: str, reason: str,
                          actor_id: UUID | None = None) -> bool:
    """Best-effort transition used by system actions (job_dead, refusals, approval outcomes)."""
    if case.status == to.value:
        return True
    try:
        case_state.transition(db, case, to, actor_type=actor_type, actor_id=actor_id, reason=reason)
        return True
    except case_state.IllegalTransition as exc:
        log.info("transition skipped", extra={"from": case.status, "to": to.value, "why": str(exc)})
        audit.record(db, actor_type=actor_type, actor_id=actor_id, action="case.transition_skipped",
                     case_id=case.id, payload={"from": case.status, "to": to.value, "reason": reason,
                                               "error": str(exc)})
        return False


def upsert_fact(db: Session, case_id: UUID, *, key: str, value: str, source: str, confidence: float,
                evidence_id: UUID | None = None):
    """Record a fact, superseding (not overwriting) an active fact with the same key and a different value."""
    from resolve.core.models import Fact

    prev = db.execute(select(Fact).where(Fact.case_id == case_id, Fact.key == key, Fact.superseded_by_id.is_(None))
                      .order_by(Fact.created_at.desc()).limit(1)).scalar_one_or_none()
    if prev is not None and prev.value.strip() == value.strip():
        return prev
    fact = Fact(case_id=case_id, key=key, value=value, source=source, confidence=confidence, evidence_id=evidence_id)
    db.add(fact)
    db.flush()
    if prev is not None:
        prev.superseded_by_id = fact.id
        db.flush()
    return fact
