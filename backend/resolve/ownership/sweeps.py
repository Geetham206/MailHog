"""Scheduler sweeps run by the periodic `scheduler_tick` job (E-0…E-5, F-4).

Each sweep is independent (own transaction, errors isolated by the caller) and idempotent: repeated ticks do
not repeat an action, because each action leaves a durable marker — a follow-up row, an audit event, or a
job idempotency key. Every action is audited (E-9).
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from resolve.agent.common import notify_users, transition_if_allowed, users_with_role
from resolve.core import audit, jobs
from resolve.core.enums import (
    ApprovalStatus,
    AuthorType,
    CaseStatus,
    FollowUpKind,
    FollowUpStatus,
    PrdStatus,
    QuestionStatus,
    Role,
    TicketStatus,
    ValidationKind,
)
from resolve.core.logging import get_logger
from resolve.core.models import (
    Approval,
    AuditEvent,
    Case,
    FixAttempt,
    FollowUp,
    KnowledgeItem,
    OpenQuestion,
    Prd,
    Ticket,
    TicketLink,
    User,
    Validation,
)
from resolve.ownership import followups
from resolve.ownership.progress import post_progress

log = get_logger(__name__)

MAINTENANCE_TITLE = "Knowledge maintenance (stale or conflicting items)"  # see knowledge.feedback_examples

STALE_TICKET_DAYS = float(os.getenv("STALE_TICKET_DAYS", "2"))
BLOCKED_NOTE_EVERY = timedelta(hours=24)
OPEN_TICKET = (TicketStatus.todo.value, TicketStatus.in_progress.value, TicketStatus.in_review.value)
DONE_TICKET = (TicketStatus.done.value, TicketStatus.wont_do.value)
ACTIVE_CASE = ~Case.status.in_([CaseStatus.closed.value])
ESCALATE_APPROVAL_TO = {
    Role.engineer.value: Role.eng_lead, Role.eng_lead.value: Role.admin,
    Role.ops_manager.value: Role.admin, Role.product_manager.value: Role.admin,
    Role.compliance_officer.value: Role.admin, Role.admin.value: Role.admin,
}
PR_NUMBER_RE = re.compile(r"/pulls?/(\d+)")


def _now() -> datetime:
    return datetime.now(UTC)


def _audited(db: Session, case_id: UUID | None, action: str, key: str, value: str) -> bool:
    q = select(exists().where(AuditEvent.action == action, AuditEvent.payload[key].astext == value))
    if case_id is not None:
        q = select(exists().where(AuditEvent.case_id == case_id, AuditEvent.action == action,
                                  AuditEvent.payload[key].astext == value))
    return bool(db.execute(q).scalar())


# ---------------------------------------------------------------- 1. tickets (E-1, E-2)
def _ticket_owner(db: Session, t: Ticket) -> User | None:
    if t.assignee_id:
        u = db.get(User, t.assignee_id)
        if u is not None and u.is_active:
            return u
    role = Role.product_manager if t.prd_id else Role.eng_lead
    people = users_with_role(db, role)
    return people[0] if people else None


def blocker_chain(db: Session, t: Ticket, _seen: set | None = None) -> list[Ticket]:
    """Tickets `t` waits on (depends_on targets / blocks sources) that are not done, followed to the root."""
    seen = _seen if _seen is not None else {t.id}
    deps = db.execute(select(Ticket).join(TicketLink, or_(
        and_(TicketLink.from_ticket_id == t.id, TicketLink.to_ticket_id == Ticket.id,
             TicketLink.kind == "depends_on"),
        and_(TicketLink.to_ticket_id == t.id, TicketLink.from_ticket_id == Ticket.id, TicketLink.kind == "blocks"),
    )).where(~Ticket.status.in_(DONE_TICKET))).scalars().all()
    chain: list[Ticket] = []
    for d in deps:
        if d.id in seen:
            continue
        seen.add(d.id)
        chain.append(d)
        chain.extend(blocker_chain(db, d, seen))
    return chain


def ticket_sweep(db: Session) -> dict:
    stale_cut = _now() - timedelta(days=STALE_TICKET_DAYS)
    stale = db.execute(select(Ticket).join(Case, Case.id == Ticket.case_id).where(
        Ticket.status.in_(OPEN_TICKET), Ticket.updated_at < stale_cut, ACTIVE_CASE)).scalars().all()
    n_stale = 0
    for t in stale:
        owner = _ticket_owner(db, t)
        if owner is None:
            continue
        followups.schedule(db, case_id=t.case_id, target_user_id=owner.id, kind=FollowUpKind.stale_ticket,
                           reason=f"{t.key} “{t.title}” has had no update for {STALE_TICKET_DAYS:g}+ days "
                                  f"(status {t.status}) [ticket:{t.key}]", at=_now(),
                           actor_type=AuthorType.system.value)
        n_stale += 1

    blocked = db.execute(select(Ticket).join(Case, Case.id == Ticket.case_id).where(
        Ticket.status == TicketStatus.blocked.value, ACTIVE_CASE)).scalars().all()
    n_blocked = 0
    for t in blocked:
        tag = f"[blocked:{t.key}]"
        recent = db.execute(select(exists().where(FollowUp.case_id == t.case_id, FollowUp.reason.contains(tag),
                                                  FollowUp.created_at > _now() - BLOCKED_NOTE_EVERY))).scalar()
        if recent:
            continue
        chain = blocker_chain(db, t)
        root = chain[-1] if chain else None
        owner = _ticket_owner(db, root) if root else _ticket_owner(db, t)
        if owner is None:
            continue
        why = (f"{t.key} is blocked by {' → '.join(c.key for c in chain)} (root: {root.key} “{root.title}”, "
               f"status {root.status})" if root else f"{t.key} “{t.title}” is blocked (no blocking ticket linked — "
                                                       "check its comments, e.g. an open PRD conflict)")
        followups.schedule(db, case_id=t.case_id, target_user_id=owner.id, kind=FollowUpKind.stale_ticket,
                           reason=f"{why}. Please unblock or update it. {tag}", at=_now(),
                           actor_type=AuthorType.system.value)
        case = db.get(Case, t.case_id)
        post_progress(db, case, f"Delivery note: {why}. I've asked {owner.name} to unblock it.",
                      milestone="ticket.blocked_chased")
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="ticket.blocker_chased",
                     case_id=t.case_id, payload={"ticket": t.key, "chain": [c.key for c in chain],
                                                 "owner_id": str(owner.id)})
        n_blocked += 1
    return {"stale_followups": n_stale, "blocked_chased": n_blocked}


# ---------------------------------------------------------------- 2. PRs
def pr_number(url: str | None) -> int | None:
    m = PR_NUMBER_RE.search(url or "")
    return int(m.group(1)) if m else None


def pr_sweep(db: Session, adapters) -> dict:
    if adapters.git_host is None:
        return {"skipped": "no git host"}
    rows = db.execute(select(Case, FixAttempt).join(FixAttempt, FixAttempt.case_id == Case.id).where(
        Case.status.in_([CaseStatus.awaiting_approval.value, CaseStatus.in_delivery.value]),
        FixAttempt.pr_url.is_not(None)).order_by(FixAttempt.attempt_no.desc())).all()
    latest: dict[UUID, tuple[Case, FixAttempt]] = {}
    for case, att in rows:
        latest.setdefault(case.id, (case, att))
    merged = closed = 0
    for case, att in latest.values():
        number = pr_number(att.pr_url)
        if number is None:
            continue
        try:
            pr = adapters.git_host.get_pull_request(number)
        except Exception as exc:  # noqa: BLE001 - one bad PR must not stop the sweep
            log.warning("PR lookup failed", extra={"pr": number, "error": str(exc)})
            continue
        if pr.get("merged"):
            if case.status == CaseStatus.awaiting_approval.value:
                transition_if_allowed(db, case, CaseStatus.in_delivery, actor_type=AuthorType.system.value,
                                      reason=f"PR #{number} merged")
            key = f"validation:repro_rerun:{case.id}:pr{number}"
            if not db.execute(select(exists().where(AuditEvent.case_id == case.id, AuditEvent.action == "pr.merged",
                                                    AuditEvent.payload["pr_number"].astext == str(number)))).scalar():
                audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="pr.merged",
                             case_id=case.id, payload={"pr_number": number, "pr_url": att.pr_url,
                                                       "merged_at": str(pr.get("merged_at"))})
                post_progress(db, case, f"The fix (PR #{number}) has been merged by the team. I'm now re-running the "
                                        "original checks against the merged code.", milestone="pr.merged")
            jobs.enqueue(db, "validation_run", case_id=case.id,
                         payload={"case_id": str(case.id), "kind": ValidationKind.repro_rerun.value,
                                  "pr_number": number}, idempotency_key=key)
            merged += 1
        elif pr.get("state") == "closed":
            if not _audited(db, case.id, "pr.closed_unmerged", "pr_number", str(number)):
                audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="pr.closed_unmerged",
                             case_id=case.id, payload={"pr_number": number, "pr_url": att.pr_url})
            jobs.enqueue(db, "agent_turn", case_id=case.id,
                         payload={"trigger": "followup", "reason": "pr_closed", "pr_number": number,
                                  "pr_url": att.pr_url},
                         idempotency_key=f"pr_closed:{case.id}:{number}")
            closed += 1
    return {"checked": len(latest), "merged": merged, "closed_unmerged": closed}


# ---------------------------------------------------------------- 3. approvals (E-5)
def approval_sweep(db: Session) -> dict:
    now = _now()
    rows = db.execute(select(Approval).where(Approval.status == ApprovalStatus.pending.value,
                                             Approval.due_at < now)).scalars().all()
    reminded = escalated = expired = 0
    expired_groups: set[UUID] = set()
    for a in rows:
        span = max(a.due_at - a.created_at, timedelta(minutes=1))
        case = db.get(Case, a.case_id)
        label = f"CASE-{case.number}" if case else str(a.case_id)
        what = str((a.payload or {}).get("summary") or a.subject_type.replace("_", " "))[:300]
        if now >= a.created_at + 3 * span:
            a.status = ApprovalStatus.expired.value
            a.decided_at = now
            expired_groups.add(a.group_id)
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.expired",
                         case_id=a.case_id, payload={"approval_id": str(a.id), "group_id": str(a.group_id),
                                                     "required_role": a.required_role})
            expired += 1
        elif now >= a.created_at + 2 * span:
            if _audited(db, a.case_id, "approval.escalated", "approval_id", str(a.id)):
                continue
            to = ESCALATE_APPROVAL_TO.get(a.required_role, Role.admin)
            people = [u.id for u in users_with_role(db, to)] + [u.id for u in users_with_role(db, a.required_role)]
            notify_users(db, people, title=f"Overdue approval escalated: {label}",
                         body=(f"An approval for the {a.required_role.replace('_', ' ')} role has been waiting since "
                               f"{a.created_at:%d %b %H:%M} UTC (due {a.due_at:%d %b %H:%M} UTC): {what}. "
                               f"Escalated to {to.value.replace('_', ' ')}."), case_id=a.case_id, email=True)
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.escalated",
                         case_id=a.case_id, payload={"approval_id": str(a.id), "group_id": str(a.group_id),
                                                     "required_role": a.required_role, "escalated_to": to.value})
            escalated += 1
        else:
            if _audited(db, a.case_id, "approval.reminded", "approval_id", str(a.id)):
                continue
            notify_users(db, [u.id for u in users_with_role(db, a.required_role)],
                         title=f"Reminder: approval overdue on {label}",
                         body=f"Your decision is overdue (due {a.due_at:%d %b %H:%M} UTC): {what}", case_id=a.case_id,
                         email=True)
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.reminded",
                         case_id=a.case_id, payload={"approval_id": str(a.id), "group_id": str(a.group_id),
                                                     "required_role": a.required_role})
            reminded += 1
    db.flush()
    for gid in expired_groups:
        others = db.execute(select(Approval).where(Approval.group_id == gid,
                                                   Approval.status == ApprovalStatus.pending.value)).scalars().all()
        for o in others:
            o.status = ApprovalStatus.cancelled.value
            o.decided_at = now
        first = db.execute(select(Approval).where(Approval.group_id == gid).limit(1)).scalar_one()
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.group_completed",
                     case_id=first.case_id, payload={"group_id": str(gid), "outcome": "rejected", "expired": True})
        jobs.enqueue(db, "approval_decided", case_id=first.case_id,
                     payload={"group_id": str(gid), "outcome": "rejected", "expired": True},
                     idempotency_key=f"approval_decided:{gid}")
    return {"overdue": len(rows), "reminded": reminded, "escalated": escalated, "expired": expired}


# ---------------------------------------------------------------- 4. follow-ups (E-3, E-4)
_LEVEL_TITLES = {1: "Reminder", 2: "Nudge", 3: "Escalation"}


def _obsolete(db: Session, f: FollowUp) -> str | None:
    case = db.get(Case, f.case_id)
    if case is None or case.status == CaseStatus.closed.value:
        return "case closed"
    qid = followups.question_id_of(f)
    if qid is not None:
        q = db.get(OpenQuestion, qid)
        if q is None or q.status != QuestionStatus.open.value:
            return "question answered or dropped"
    m = re.search(r"\[ticket:([A-Z]+-\d+)\]", f.reason or "")
    if m:
        t = db.execute(select(Ticket).where(Ticket.key == m.group(1))).scalar_one_or_none()
        if t is None or t.status in DONE_TICKET or t.updated_at > f.created_at:
            return "ticket moved"
    m = re.search(r"\[blocked:([A-Z]+-\d+)\]", f.reason or "")
    if m:
        t = db.execute(select(Ticket).where(Ticket.key == m.group(1))).scalar_one_or_none()
        if t is None or t.status != TicketStatus.blocked.value:
            return "ticket unblocked"
    m = re.search(r"\[knowledge:([0-9a-f-]{36})\]", f.reason or "")
    if m:
        item = db.get(KnowledgeItem, UUID(m.group(1)))
        if item is None or item.review_due_at is None or item.review_due_at >= datetime.now(UTC).date():
            return "knowledge item re-verified"
    m = re.search(r"\[validation:([0-9a-f-]{36})\]", f.reason or "")
    if m:
        v = db.get(Validation, UUID(m.group(1)))
        if v is None or v.result != "pending":
            return "validation answered"
    return None


def followup_sweep(db: Session) -> dict:
    due = db.execute(select(FollowUp).where(FollowUp.status == FollowUpStatus.scheduled.value,
                                            FollowUp.next_run_at <= _now()).order_by(FollowUp.next_run_at)
                     .limit(200)).scalars().all()
    sent = closed = handed_back = 0
    for f in due:
        why = _obsolete(db, f)
        if why:
            f.status = FollowUpStatus.done.value if "closed" not in why else FollowUpStatus.cancelled.value
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="followup.closed",
                         case_id=f.case_id, payload={"follow_up_id": str(f.id), "why": why})
            closed += 1
            continue
        case = db.get(Case, f.case_id)
        if f.attempts >= followups.MAX_ATTEMPTS:
            f.status = FollowUpStatus.done.value
            qid = followups.question_id_of(f)
            q = db.get(OpenQuestion, qid) if qid else None
            system_case = case.title == MAINTENANCE_TITLE  # knowledge re-verification: humans only
            if not system_case and ((q is not None and q.blocking) or f.kind in (
                    FollowUpKind.validation_check.value, FollowUpKind.info_request.value)):
                jobs.enqueue(db, "agent_turn", case_id=f.case_id,
                             payload={"trigger": "followup", "reason": "follow_ups_exhausted",
                                      "follow_up_id": str(f.id), "question_id": str(qid) if qid else None,
                                      "kind": f.kind, "detail": f.reason[:500], "attempts": f.attempts},
                             idempotency_key=f"followup_exhausted:{f.id}")
                handed_back += 1
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="followup.exhausted",
                         case_id=f.case_id, payload={"follow_up_id": str(f.id), "attempts": f.attempts})
            continue
        f.attempts += 1
        level = min(f.attempts, 3)
        target = db.get(User, f.target_user_id)
        recipients = [f.target_user_id]
        if level >= 3 and target is not None:
            mgr = followups.MANAGER_ROLE.get(target.role, Role.admin)
            recipients += [u.id for u in users_with_role(db, mgr) if u.id != target.id]
        text = f.reason.split(followups.QUESTION_TAG)[0].strip()
        text = re.sub(r"\s*\[(ticket|blocked|validation):[^\]]+\]", "", text)
        notify_users(db, recipients, title=f"{_LEVEL_TITLES[level]}: CASE-{case.number} — {f.kind.replace('_', ' ')}",
                     body=(f"{text}\n\n" + ("This is a gentle reminder." if level == 1 else
                                            "We still need this to move forward." if level == 2 else
                                            f"Escalated: no response after {f.attempts - 1} reminders "
                                            f"to {target.name if target else 'the owner'}.")),
                     case_id=f.case_id, email=True)
        f.next_run_at = _now() + timedelta(hours=followups.CADENCE_HOURS[min(f.attempts, len(followups.CADENCE_HOURS)) - 1])
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="followup.sent", case_id=f.case_id,
                     payload={"follow_up_id": str(f.id), "kind": f.kind, "attempt": f.attempts, "level": level,
                              "recipients": [str(r) for r in recipients], "next_run_at": f.next_run_at.isoformat()})
        sent += 1
    db.flush()
    return {"due": len(due), "sent": sent, "closed": closed, "handed_back": handed_back}


# ---------------------------------------------------------------- 5. delivery
def delivery_complete(db: Session, case: Case) -> bool:
    statuses = db.execute(select(Ticket.status).where(Ticket.case_id == case.id)).scalars().all()
    return bool(statuses) and all(s in DONE_TICKET for s in statuses) and TicketStatus.done.value in statuses


def enqueue_delivery_validation(db: Session, case: Case) -> str | None:
    from resolve.ownership.validation import sql_metrics

    prd, metrics = sql_metrics(db, case)
    kind = ValidationKind.metric_check if metrics else ValidationKind.requester_confirmation
    version = prd.approved_version if prd else 0
    reopens = db.execute(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.case_id == case.id, AuditEvent.action == "case.reopened")).scalar() or 0
    jobs.enqueue(db, "validation_run", case_id=case.id, payload={"case_id": str(case.id), "kind": kind.value},
                 idempotency_key=f"validation:{kind.value}:{case.id}:prd-v{version}:r{reopens}")
    return kind.value


def delivery_sweep(db: Session) -> dict:
    cases = db.execute(select(Case).where(Case.status == CaseStatus.in_delivery.value, exists().where(
        Prd.case_id == Case.id, Prd.status != PrdStatus.superseded.value))).scalars().all()
    queued = 0
    for case in cases:
        if delivery_complete(db, case):
            enqueue_delivery_validation(db, case)
            queued += 1
    return {"prd_cases_in_delivery": len(cases), "validations_queued": queued}
