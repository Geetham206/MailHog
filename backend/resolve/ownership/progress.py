"""Progress to the requester (E-6): milestone updates in plain language and the daily digest."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from resolve.agent.common import notify_users, post_message
from resolve.core import audit
from resolve.core.enums import AuthorType, CaseStatus, TicketStatus
from resolve.core.models import Approval, Case, FollowUp, OpenQuestion, Ticket, User

STATUS_TEXT = {
    "new": "received — I'm reading it", "gathering": "understanding the problem",
    "triaged": "understood and classified", "investigating": "investigating the cause",
    "fixing": "a fix is being prepared and tested", "awaiting_approval": "waiting for an approval",
    "prd_drafting": "writing the requirements (PRD)", "prd_review": "requirements are with approvers",
    "in_delivery": "being delivered by the team", "waiting_on_requester": "waiting for your answer",
    "escalated": "with a specialist team", "validating": "checking that the outcome is correct",
    "resolved": "resolved — please confirm", "reopened": "reopened — looking again", "closed": "closed",
}
DONE = (TicketStatus.done.value, TicketStatus.wont_do.value)


def status_text(status: str) -> str:
    return STATUS_TEXT.get(status, status)


def ticket_counts(db: Session, case_id: UUID) -> dict[str, int]:
    rows = db.execute(select(Ticket.status, func.count()).where(Ticket.case_id == case_id).group_by(Ticket.status)).all()
    return {s: n for s, n in rows}


def post_progress(db: Session, case: Case, text: str, *, email: bool = False, milestone: str | None = None,
                  actor_type: AuthorType = AuthorType.system) -> None:
    post_message(db, case, text, author_type=actor_type, meta={"kind": "progress", "milestone": milestone})
    notify_users(db, [case.requester_id], title=f"Update on CASE-{case.number}", body=text, case_id=case.id,
                 email=email)
    audit.record(db, actor_type=actor_type.value, actor_id=None, action="progress.posted", case_id=case.id,
                 payload={"milestone": milestone, "text": text[:500], "email": email})


def milestone_update(db: Session, case: Case, ticket: Ticket, frm: str | None, to: str) -> str | None:
    """Plain-language update for the requester at milestones only (in_progress, blocked, done)."""
    counts = ticket_counts(db, case.id)
    total = sum(counts.values())
    done = sum(counts.get(s, 0) for s in DONE)
    if to == TicketStatus.in_progress.value:
        started = sum(counts.get(s, 0) for s in ("in_progress", "in_review", "done"))
        if started > 1 or frm == TicketStatus.blocked.value:
            return None  # only the first start is a milestone (an unblock is reported below)
        text = f"Work has started on your request: “{ticket.title}” is now in progress ({total} items planned)."
    elif to == TicketStatus.blocked.value:
        text = (f"Heads-up: “{ticket.title}” ({ticket.key}) is blocked. I'm chasing whoever owns the blocker and "
                "will tell you when it moves again.")
    elif to == TicketStatus.done.value:
        if done >= total:
            text = f"All {total} delivery items are done. Next I'll check that the outcome is what you asked for."
        elif ticket.kind in ("story", "epic", "bug"):
            text = f"“{ticket.title}” is done — {done} of {total} items complete."
        else:
            return None
    else:
        return None
    post_progress(db, case, text, email=to == TicketStatus.blocked.value, milestone=f"ticket.{to}")
    return text


# ---------------------------------------------------------------- digest
def _waiting_on(db: Session, case: Case) -> str | None:
    roles = db.execute(select(Approval.required_role).where(Approval.case_id == case.id,
                                                            Approval.status == "pending").distinct()).scalars().all()
    if roles:
        return "approval from " + ", ".join(r.replace("_", " ") for r in roles)
    q = db.execute(select(OpenQuestion).where(OpenQuestion.case_id == case.id, OpenQuestion.status == "open",
                                              OpenQuestion.blocking.is_(True)).limit(1)).scalar_one_or_none()
    if q is not None:
        if q.asked_to_user_id == case.requester_id or q.asked_to_user_id is None:
            return "your answer"
        u = db.get(User, q.asked_to_user_id)
        return f"an answer from {u.name if u else 'a colleague'}"
    return None


def _next_step(db: Session, case: Case) -> str | None:
    if case.status == CaseStatus.in_delivery.value:
        c = ticket_counts(db, case.id)
        total = sum(c.values())
        if total:
            return f"{sum(c.get(s, 0) for s in DONE)} of {total} delivery items done"
    f = db.execute(select(FollowUp).where(FollowUp.case_id == case.id, FollowUp.status == "scheduled")
                   .order_by(FollowUp.next_run_at).limit(1)).scalar_one_or_none()
    if f is not None:
        return f"next check-in {f.next_run_at:%d %b}"
    return None


def digest_entries(db: Session, requester_id: UUID) -> list[dict]:
    cases = db.execute(select(Case).where(Case.requester_id == requester_id, Case.status != CaseStatus.closed.value)
                       .order_by(Case.updated_at.desc())).scalars().all()
    return [{"label": f"CASE-{c.number}", "title": c.title, "status": c.status, "status_text": status_text(c.status),
             "waiting_on": _waiting_on(db, c), "next_step": _next_step(db, c)} for c in cases]


def send_digests(db: Session) -> int:
    from resolve.integrations.registry import get_adapters

    requester_ids = db.execute(select(Case.requester_id).where(Case.status != CaseStatus.closed.value).distinct()
                               ).scalars().all()
    notifier = get_adapters().notifier
    sent = 0
    today = datetime.now(UTC).date().isoformat()
    for rid in requester_ids:
        entries = digest_entries(db, rid)
        if not entries:
            continue
        body = "\n".join(f"• {e['label']} — {e['title']}: {e['status_text']}"
                         + (f" (waiting on {e['waiting_on']})" if e["waiting_on"] else "") for e in entries)
        notifier.notify(rid, f"Your open cases — {today}", body, case_id=None, email=True, db=db, template="digest",
                        context={"cases": entries})
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="digest.sent", case_id=None,
                     payload={"user_id": str(rid), "cases": [e["label"] for e in entries]})
        sent += 1
    return sent
