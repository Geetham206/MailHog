"""Feedback-driven learning (F-6, F-7) and the Session 3 context providers (CONTRACTS §9.1).

- `store_feedback`: thumbs up/down and corrections on classifications, answers, PRD sections, fixes.
- `examples_for(db, case_text, k=3)`: classification corrections on similar past cases, used as few-shot
  examples in the agent context ("Lessons from past corrections").
- Context providers: "Lessons from past corrections", "Active PRD and decisions", "Tickets and delivery
  status", "People on this case". `register_all()` is called at worker start.
- `staleness_sweep`: knowledge items past `review_due_at` → a follow-up to the owner role ("please re-verify")
  on the standing "Knowledge maintenance" case (follow-ups need a case).
- `flag_conflict`: records a feedback row and a follow-up to the higher-authority item's owner.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.core import audit
from resolve.core.enums import AuthorType, CaseStatus, FeedbackVerdict, FollowUpKind, KnowledgeKind, Role
from resolve.core.logging import get_logger
from resolve.core.models import (
    Approval,
    Case,
    CaseWatcher,
    Conflict,
    Feedback,
    KnowledgeItem,
    Message,
    Ticket,
    User,
)

log = get_logger(__name__)

FEEDBACK_TARGETS = {"classification", "answer", "message", "prd_section", "prd", "fix", "knowledge", "decision",
                    "ticket"}
MAINTENANCE_TITLE = "Knowledge maintenance (stale or conflicting items)"
MAX_EXAMPLE_DISTANCE = 0.45  # cosine distance (similarity > 0.55)


class FeedbackError(ValueError):
    pass


# ---------------------------------------------------------------- feedback
def store_feedback(db: Session, *, user: User, target_type: str, verdict: str, case_id: UUID | None = None,
                   target_id: UUID | None = None, correction: str | None = None) -> Feedback:
    if target_type not in FEEDBACK_TARGETS:
        raise FeedbackError(f"target_type must be one of {sorted(FEEDBACK_TARGETS)}")
    verdict = FeedbackVerdict(verdict).value
    if verdict == FeedbackVerdict.correction.value and not (correction or "").strip():
        raise FeedbackError("a correction needs the corrected text")
    fb = Feedback(case_id=case_id, target_type=target_type, target_id=target_id, verdict=verdict,
                  correction=(correction or None), user_id=user.id)
    db.add(fb)
    db.flush()
    audit.record(db, actor_type=AuthorType.user.value, actor_id=user.id, action="feedback.recorded", case_id=case_id,
                 payload={"feedback_id": str(fb.id), "target_type": target_type,
                          "target_id": str(target_id) if target_id else None, "verdict": verdict,
                          "correction": (correction or "")[:500]})
    if case_id is not None:  # make sure the case is findable as a few-shot example later
        case = db.get(Case, case_id)
        if case is not None:
            try:
                from resolve.agent.case_index import upsert_case_embedding

                upsert_case_embedding(db, case)
            except Exception:  # noqa: BLE001
                log.exception("case embedding refresh after feedback failed")
    return fb


def examples_for(db: Session, case_text: str, k: int = 3, *, exclude_case_id: UUID | None = None) -> list[dict]:
    from resolve.agent.case_index import CaseEmbedding
    from resolve.knowledge.embed import embed

    has_any = db.execute(select(Feedback.id).where(Feedback.target_type == "classification",
                                                   Feedback.verdict == FeedbackVerdict.correction.value,
                                                   Feedback.case_id.is_not(None)).limit(1)).first()
    if not has_any:
        return []
    vec = embed([case_text[:4000]])[0]
    dist = CaseEmbedding.embedding.cosine_distance(vec)
    q = (select(Feedback, Case, dist.label("d")).join(Case, Case.id == Feedback.case_id)
         .join(CaseEmbedding, CaseEmbedding.case_id == Case.id)
         .where(Feedback.target_type == "classification", Feedback.verdict == FeedbackVerdict.correction.value)
         .order_by(dist).limit(k * 2))
    if exclude_case_id:
        q = q.where(Case.id != exclude_case_id)
    out, seen = [], set()
    for fb, case, d in db.execute(q).all():
        if float(d) > MAX_EXAMPLE_DISTANCE or case.id in seen:
            continue
        seen.add(case.id)
        out.append({"case": f"CASE-{case.number}", "title": case.title, "summary": (case.summary or "")[:400],
                    "correction": fb.correction, "similarity": round(1 - float(d), 3)})
        if len(out) >= k:
            break
    return out


# ---------------------------------------------------------------- context providers
def lessons_provider(db: Session, case: Case) -> str | None:
    from resolve.agent.case_index import case_text

    try:
        text = case_text(db, case)
        examples = examples_for(db, text, 3, exclude_case_id=case.id)
        lessons = []
        if db.execute(select(KnowledgeItem.id).where(KnowledgeItem.kind == KnowledgeKind.feedback.value).limit(1)).first():
            from resolve.knowledge.search import search

            lessons = [h for h in search(db, text, kinds=[KnowledgeKind.feedback], k=3) if h.score > 0.3]
    except Exception:  # noqa: BLE001
        log.exception("lessons provider failed")
        return None
    if not examples and not lessons:
        return None
    lines = []
    for e in examples:
        lines.append(f"- {e['case']} “{e['title']}” (similarity {e['similarity']}): a human corrected the "
                     f"classification — {e['correction']}")
    for h in lessons:
        lines.append(f"- Lesson (authority {h.authority}): {h.title} — {h.snippet[:300]}")
    return ("Similar past cases where the first call was corrected — weigh these before classifying:\n"
            + "\n".join(lines))


def prd_provider(db: Session, case: Case) -> str | None:
    from resolve.pm import prd as prdmod

    p = prdmod.prd_for_case(db, case.id)
    if p is None:
        return None
    content = prdmod.current_content(db, p)
    filled = [s for s in prdmod.SECTIONS if content.get(s) not in (None, "", [], {}) and not (
        isinstance(content.get(s), dict) and not any(content[s].values()))]
    empty = [s for s in prdmod.SECTIONS if s not in filled]
    lines = [f"PRD “{p.title}” — v{p.current_version}, status {p.status}"
             + (f", last approved v{p.approved_version}" if p.approved_version else ", never approved"),
             f"Filled sections: {', '.join(filled) or 'none'}", f"Empty sections: {', '.join(empty) or 'none'}"]
    decisions = prdmod.decision_rows(db, p.id)
    if decisions:
        lines.append("Decisions:")
        for d in decisions:
            extra = f"; agreed by {', '.join(d['agreed_by'])} {d['agreed_at']}" if d["agreed_by"] else ""
            link = f"; superseded by {d['superseded_by']}" if d["superseded_by"] else ""
            lines.append(f"- {d['code']} [{d['status']}] ({d['section'] or 'general'}): {d['statement']}{extra}{link}")
    locked = prdmod.locked_sections(db, p.id)
    if locked:
        lines.append("Locked (do not edit; raise a conflict instead): "
                     + ", ".join(f"{k} ← {'/'.join(v)}" for k, v in locked.items()))
    from resolve.pm.conflicts import conflict_label

    for c in db.execute(select(Conflict).where(Conflict.prd_id == p.id, Conflict.status == "open")).scalars():
        lines.append(f"OPEN CONFLICT {conflict_label(db, c)} (id {c.id}) on decision {_code(db, c.decision_id)}: "
                     f"“{c.conflicting_statement[:200]}” — "
                     f"{len([o for o in c.options or [] if o.get('key') != '_rationale'])} option(s) drafted")
    pending = db.execute(select(Approval.subject_type, Approval.required_role).where(
        Approval.case_id == case.id, Approval.status == "pending",
        Approval.subject_type.in_(["prd_version", "decision", "conflict_resolution"]))).all()
    if pending:
        lines.append("Pending PRD approvals: " + ", ".join(f"{s} ({r})" for s, r in pending))
    return "\n".join(lines)


def _code(db: Session, decision_id: UUID) -> str:
    from resolve.core.models import Decision

    d = db.get(Decision, decision_id)
    return d.code if d else "?"


def tickets_provider(db: Session, case: Case) -> str | None:
    tickets = db.execute(select(Ticket).where(Ticket.case_id == case.id).order_by(Ticket.created_at)).scalars().all()
    if not tickets:
        return None
    from resolve.ownership.progress import ticket_counts

    counts = ticket_counts(db, case.id)
    lines = ["Counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))]
    names: dict = {}
    for t in tickets[:40]:
        if t.assignee_id and t.assignee_id not in names:
            u = db.get(User, t.assignee_id)
            names[t.assignee_id] = u.name if u else "?"
        lines.append(f"- {t.key} [{t.kind}, {t.status}] {t.title}"
                     + (f" — {names[t.assignee_id]}" if t.assignee_id else " — unassigned")
                     + (f" ({t.prd_section})" if t.prd_section else "")
                     + f", updated {t.updated_at:%Y-%m-%d}")
    if len(tickets) > 40:
        lines.append(f"… {len(tickets) - 40} more (get_ticket_status)")
    return "\n".join(lines)


def people_provider(db: Session, case: Case) -> str | None:
    ids = [case.requester_id]
    ids += list(db.execute(select(CaseWatcher.user_id).where(CaseWatcher.case_id == case.id)).scalars())
    ids += list(db.execute(select(Message.author_id).where(Message.case_id == case.id,
                                                           Message.author_id.is_not(None)).distinct()).scalars())
    ids += list(db.execute(select(Approval.approver_id).where(Approval.case_id == case.id,
                                                              Approval.approver_id.is_not(None))).scalars())
    ids += list(db.execute(select(Ticket.assignee_id).where(Ticket.case_id == case.id,
                                                            Ticket.assignee_id.is_not(None))).scalars())
    people = [db.get(User, u) for u in dict.fromkeys(ids)]
    lines = [f"- {u.name} — {u.role}, team {u.team or '-'} — user_id {u.id}" + (" (requester)" if u.id ==
                                                                                 case.requester_id else "")
             for u in people if u is not None]
    roles = db.execute(select(User.role, User.name, User.id).where(User.is_active.is_(True),
                                                                   User.role != Role.requester.value)
                       .order_by(User.role)).all()
    lines.append("Role holders: " + "; ".join(f"{r}: {n} ({i})" for r, n, i in roles))
    return "\n".join(lines)


def register_all() -> None:
    from resolve.agent.context import register_context_provider

    register_context_provider("Lessons from past corrections", lessons_provider)
    register_context_provider("Active PRD and decisions", prd_provider)
    register_context_provider("Tickets and delivery status", tickets_provider)
    register_context_provider("People on this case", people_provider)


# ---------------------------------------------------------------- staleness / conflicts (F-7)
def maintenance_case(db: Session) -> Case:
    case = db.execute(select(Case).where(Case.title == MAINTENANCE_TITLE).limit(1)).scalar_one_or_none()
    if case is not None:
        return case
    admin = db.execute(select(User).where(User.role == Role.admin.value, User.is_active.is_(True))
                       .order_by(User.email).limit(1)).scalar_one()
    case = Case(title=MAINTENANCE_TITLE, requester_id=admin.id, owner_id=admin.id, status=CaseStatus.triaged.value,
                type="undetermined", priority="P4",
                summary="System case that carries re-verification follow-ups for stale or conflicting knowledge.")
    db.add(case)
    db.flush()
    db.add(Message(case_id=case.id, author_type=AuthorType.system.value, author_id=None,
                   body="This system case collects follow-ups asking knowledge owners to re-verify stale or "
                        "conflicting knowledge items. It is not handled by the agent.", meta={"kind": "system"}))
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="case.created", case_id=case.id,
                 payload={"title": MAINTENANCE_TITLE, "system": True})
    return case


def _owner_role(owner: str | None) -> Role:
    try:
        return Role((owner or "").strip().lower())
    except ValueError:
        return Role.product_manager


def staleness_sweep(db: Session) -> dict:
    from resolve.ownership import followups

    today = date.today()
    items = db.execute(select(KnowledgeItem).where(KnowledgeItem.review_due_at.is_not(None),
                                                   KnowledgeItem.review_due_at < today)).scalars().all()
    if not items:
        return {"stale": 0}
    case = maintenance_case(db)
    scheduled = 0
    for it in items:
        role = _owner_role(it.owner)
        try:
            f = followups.schedule(db, case_id=case.id, role=role, kind=FollowUpKind.info_request,
                                   reason=(f"Please re-verify “{it.title}” ({it.kind}, source {it.source}): its review "
                                           f"date {it.review_due_at} has passed and it may be outdated. Update or "
                                           f"retire it. [knowledge:{it.id}]"),
                                   actor_type=AuthorType.system.value)
        except ValueError:
            continue
        if f.attempts == 0:
            scheduled += 1
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="knowledge.stale_flagged",
                 case_id=case.id, payload={"items": [str(i.id) for i in items][:50], "count": len(items)})
    return {"stale": len(items), "followups": scheduled}


def flag_conflict(db: Session, *, case_id: UUID, item_ids: list[UUID], explanation: str, user: User) -> dict:
    from resolve.ownership import followups

    items = [db.get(KnowledgeItem, i) for i in item_ids]
    items = [i for i in items if i is not None]
    if len(items) < 2:
        raise FeedbackError("give at least two existing knowledge item ids")
    items.sort(key=lambda i: (-i.authority, -(i.effective_from.toordinal() if i.effective_from else 0)))
    top = items[0]
    fb = Feedback(case_id=case_id, target_type="knowledge", target_id=top.id, verdict=FeedbackVerdict.correction.value,
                  correction=(f"Conflicts with {', '.join(i.title for i in items[1:])}: {explanation}")[:4000],
                  user_id=user.id)
    db.add(fb)
    db.flush()
    f = followups.schedule(db, case_id=case_id, role=_owner_role(top.owner), kind=FollowUpKind.info_request,
                           reason=(f"Knowledge conflict: “{top.title}” (authority {top.authority}) disagrees with "
                                   + "; ".join(f"“{i.title}” (authority {i.authority})" for i in items[1:])
                                   + f". {explanation} Please confirm which is correct and update or retire the other. "
                                     f"[knowledge-conflict:{top.id}]"),
                           at=None)
    audit.record(db, actor_type=AuthorType.agent.value, actor_id=None, action="knowledge.conflict_flagged",
                 case_id=case_id, payload={"feedback_id": str(fb.id), "items": [str(i.id) for i in items],
                                           "higher_authority": str(top.id), "follow_up_id": str(f.id)})
    return {"feedback_id": str(fb.id), "follow_up_id": str(f.id), "owner_role": _owner_role(top.owner).value,
            "higher_authority_item": {"id": str(top.id), "title": top.title, "authority": top.authority}}
