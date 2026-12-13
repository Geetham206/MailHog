"""Recurrence detection (F-4, B-5): clusters of similar resolved/closed cases → a "Recurring: …" problem case.

Cases resolved or closed within the last 60 days (bug / config_ops, not duplicates, not recurring-problem cases
themselves) are linked when their case embeddings have cosine similarity > 0.85; connected components of size
>= 3 become a `recurrence_signals` row (cluster key = the earliest case's id). A new signal raises a problem
case owned by the eng lead asking for a root-cause fix; later members are appended to the same signal and posted
on the problem case.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from resolve.core import audit, events, jobs
from resolve.core.enums import AuthorType, CaseStatus, CaseType, Role
from resolve.core.logging import get_logger
from resolve.core.models import Case, CaseWatcher, Classification, Message, User
from resolve.ownership.models import RecurrenceSignal

log = get_logger(__name__)

WINDOW_DAYS = 60
MIN_SIMILARITY = 0.85
MIN_CLUSTER = 3
PREFIX = "Recurring: "


def _pairs(db: Session, since: datetime) -> tuple[dict, list[tuple]]:
    rows = db.execute(text(
        """
        SELECT c.id, c.number, c.title, c.type, c.requester_id, coalesce(c.closed_at, c.updated_at) AS seen
        FROM cases c JOIN case_embeddings e ON e.case_id = c.id
        WHERE c.status IN ('resolved', 'closed') AND c.type IN ('bug', 'config_ops')
          AND c.duplicate_of_id IS NULL AND c.title NOT LIKE 'Recurring: %'
          AND coalesce(c.closed_at, c.updated_at) >= :since
          -- a case closed by a demo reset belongs to an ended demo epoch, not to real history (TF-10)
          AND NOT EXISTS (SELECT 1 FROM audit_events a WHERE a.case_id = c.id AND a.action = 'demo.reset')
        """), {"since": since}).mappings().all()
    meta = {r["id"]: dict(r) for r in rows}
    if len(meta) < MIN_CLUSTER:
        return meta, []
    pairs = db.execute(text(
        """
        SELECT a.case_id AS a, b.case_id AS b, 1 - (a.embedding <=> b.embedding) AS sim
        FROM case_embeddings a JOIN case_embeddings b ON a.case_id < b.case_id
        WHERE a.case_id = ANY(:ids) AND b.case_id = ANY(:ids)
          AND 1 - (a.embedding <=> b.embedding) > :min_sim
        """), {"ids": list(meta), "min_sim": MIN_SIMILARITY}).all()
    return meta, [(p.a, p.b, float(p.sim)) for p in pairs]


def clusters(db: Session, since: datetime) -> tuple[dict, list[list]]:
    meta, pairs = _pairs(db, since)
    parent = {cid: cid for cid in meta}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, _ in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    groups: dict = {}
    for cid in meta:
        groups.setdefault(find(cid), []).append(cid)
    out = [sorted(g, key=lambda c: meta[c]["seen"]) for g in groups.values() if len(g) >= MIN_CLUSTER]
    return meta, out


def _raise_problem_case(db: Session, sig: RecurrenceSignal, members: list, meta: dict) -> Case:
    lead = db.execute(select(User).where(User.role == Role.eng_lead.value, User.is_active.is_(True))
                      .order_by(User.email).limit(1)).scalar_one_or_none()
    if lead is None:
        lead = db.execute(select(User).where(User.role == Role.admin.value).limit(1)).scalar_one()
    label = Counter(meta[c]["type"] for c in members).most_common(1)[0][0]
    seed = meta[members[0]]
    case = Case(title=f"{PREFIX}{seed['title']}"[:300], requester_id=lead.id, owner_id=lead.id,
                status=CaseStatus.new.value, type=CaseType(label).value, priority="P2")
    db.add(case)
    db.flush()
    db.add(CaseWatcher(case_id=case.id, user_id=lead.id))
    listing = "\n".join(f"- CASE-{meta[c]['number']}: {meta[c]['title']} (resolved/closed {meta[c]['seen']:%Y-%m-%d})"
                        for c in members)
    body = (f"Recurring problem detected: {len(members)} similar cases were resolved or closed in the last "
            f"{WINDOW_DAYS} days (similarity > {MIN_SIMILARITY}).\n\n{listing}\n\nEach was fixed on its own. Please "
            "find and fix the root cause so this stops coming back.")
    msg = Message(case_id=case.id, author_type=AuthorType.system.value, author_id=None, body=body,
                  meta={"kind": "recurrence", "signal_id": str(sig.id), "case_ids": [str(c) for c in members]})
    db.add(msg)
    db.add(Classification(case_id=case.id, version=1, label=CaseType(label).value, confidence=0.9,
                          rationale=f"Recurring {label}: {len(members)} similar resolved cases", evidence_ids=[],
                          alternatives=[], created_by="agent"))
    db.flush()
    events.publish(db, case.id, "message.created", {"id": str(msg.id), "author_type": msg.author_type, "body": body})
    jobs.enqueue(db, "agent_turn", case_id=case.id, payload={"trigger": "message", "message_id": str(msg.id),
                                                              "recurrence_signal_id": str(sig.id)},
                 idempotency_key=str(msg.id))
    from resolve.agent.common import notify_users

    notify_users(db, [lead.id], title=f"Recurring problem: CASE-{case.number}", body=body, case_id=case.id, email=True)
    return case


def recurrence_sweep(db: Session) -> dict:
    since = datetime.now(UTC) - timedelta(days=WINDOW_DAYS)
    meta, groups = clusters(db, since)
    raised = updated = 0
    for members in groups:
        key = str(members[0])
        sig = db.execute(select(RecurrenceSignal).where(RecurrenceSignal.cluster_key == key)).scalar_one_or_none()
        # A cluster may have grown from an older signal whose seed is still a member.
        if sig is None:
            for s in db.execute(select(RecurrenceSignal).where(RecurrenceSignal.status != "dismissed")).scalars():
                if set(s.case_ids or []) & set(members):
                    sig = s
                    break
        first, last = meta[members[0]]["seen"], meta[members[-1]]["seen"]
        if sig is None:
            sig = RecurrenceSignal(cluster_key=key, case_ids=members, first_seen=first, last_seen=last,
                                   count=len(members), status="open")
            db.add(sig)
            db.flush()
        new_members = [c for c in members if c not in (sig.case_ids or [])]
        if sig.status == "dismissed":
            continue
        if sig.status == "open":
            sig.case_ids, sig.count, sig.last_seen = members, len(members), last
            problem = _raise_problem_case(db, sig, members, meta)
            sig.problem_case_id = problem.id
            sig.status = "raised"
            db.flush()
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="recurrence.raised",
                         case_id=problem.id, payload={"signal_id": str(sig.id), "case_ids": [str(c) for c in members],
                                                      "count": len(members)})
            raised += 1
        elif new_members:
            sig.case_ids = list(dict.fromkeys([*(sig.case_ids or []), *new_members]))
            sig.count, sig.last_seen = len(sig.case_ids), max(sig.last_seen, last)
            db.flush()
            if sig.problem_case_id:
                problem = db.get(Case, sig.problem_case_id)
                body = "It happened again: " + ", ".join(f"CASE-{meta[c]['number']}" for c in new_members) + \
                       f" (now {sig.count} similar cases)."
                db.add(Message(case_id=problem.id, author_type=AuthorType.system.value, author_id=None, body=body,
                               meta={"kind": "recurrence", "signal_id": str(sig.id)}))
                db.flush()
                events.publish(db, problem.id, "message.created", {"author_type": "system", "body": body})
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="recurrence.updated",
                         case_id=sig.problem_case_id, payload={"signal_id": str(sig.id),
                                                               "new_case_ids": [str(c) for c in new_members]})
            updated += 1
    return {"clusters": len(groups), "raised": raised, "updated": updated}
