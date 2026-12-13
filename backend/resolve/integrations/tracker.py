"""Built-in issue tracker on the `tickets` / `ticket_links` tables (TrackerAdapter, CONTRACTS §5.2).

The interface is deliberately generic so a Jira or Linear adapter can replace this class in
`integrations/registry.py` without touching callers. Mapping of the generic ticket dict:

| generic field           | tickets column          | Jira                         | Linear                   |
|-------------------------|-------------------------|------------------------------|--------------------------|
| key (returned)          | key `RES-{n}` (sequence)| issue key `PROJ-123`         | identifier `ENG-123`     |
| kind epic/story/task/bug| kind                    | issuetype Epic/Story/Task/Bug| label / parent issue     |
| title                   | title                   | summary                      | title                    |
| description             | description             | description                  | description              |
| acceptance_criteria []  | acceptance_criteria     | custom field / checklist     | description checklist    |
| status                  | status (TicketStatus)   | workflow status (mapped)     | workflow state (mapped)  |
| assignee_id             | assignee_id             | assignee accountId (lookup)  | assignee id (lookup)     |
| parent (id or key)      | parent_id               | parent / epic link           | parent issue             |
| prd_section             | prd_section             | label `prd:<section>`        | label                    |
| case_id / prd_id        | case_id / prd_id        | remote link back to Resolve  | attachment link          |
| links [{to, kind}]      | ticket_links            | issue links (blocks/relates) | relations                |

Status mapping (TicketStatus → external): todo→To Do, in_progress→In Progress, in_review→In Review,
blocked→Blocked (or flag), done→Done, wont_do→Won't Do.

`update` audits `ticket.updated`, publishes SSE `ticket.updated` on the case and, when the status changes,
enqueues `ticket_status_changed {ticket_id, from, to}` (CONTRACTS §9.3).

Session handling: see `integrations/session_binding.py` (optional `db=` keyword).
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from resolve.core import audit, events, jobs
from resolve.core.enums import AuthorType, TicketKind, TicketStatus
from resolve.core.models import Ticket, TicketLink, User
from resolve.integrations.session_binding import resolve_session

UPDATABLE = {"status", "assignee_id", "title", "description", "acceptance_criteria", "prd_section", "parent_id",
             "kind"}
LINK_KINDS = {"blocks", "depends_on", "relates"}


class TrackerError(ValueError):
    pass


def ticket_dict(t: Ticket, db: Session | None = None) -> dict:
    d: dict[str, Any] = {
        "id": str(t.id), "key": t.key, "case_id": str(t.case_id), "prd_id": str(t.prd_id) if t.prd_id else None,
        "kind": t.kind, "title": t.title, "description": t.description,
        "acceptance_criteria": t.acceptance_criteria or [], "status": t.status,
        "assignee_id": str(t.assignee_id) if t.assignee_id else None,
        "parent_id": str(t.parent_id) if t.parent_id else None, "prd_section": t.prd_section,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }
    if db is not None:
        out_links = db.execute(select(TicketLink, Ticket.key).join(Ticket, Ticket.id == TicketLink.to_ticket_id)
                               .where(TicketLink.from_ticket_id == t.id)).all()
        in_links = db.execute(select(TicketLink, Ticket.key).join(Ticket, Ticket.id == TicketLink.from_ticket_id)
                              .where(TicketLink.to_ticket_id == t.id)).all()
        d["links"] = ([{"direction": "out", "kind": lk.kind, "ticket": key} for lk, key in out_links]
                      + [{"direction": "in", "kind": lk.kind, "ticket": key} for lk, key in in_links])
    return d


class BuiltinTracker:
    """TrackerAdapter backed by Postgres. Keys come from sequence `ticket_key_seq`."""

    prefix = "RES"

    # ------------------------------------------------------------ lookup
    def _find(self, db: Session, key_or_id: str | UUID) -> Ticket:
        s = str(key_or_id)
        cond = Ticket.key == s
        with contextlib.suppress(ValueError):
            cond = or_(cond, Ticket.id == UUID(s))
        t = db.execute(select(Ticket).where(cond)).scalar_one_or_none()
        if t is None:
            raise TrackerError(f"ticket {s} not found")
        return t

    def next_key(self, db: Session) -> str:
        n = db.execute(text("SELECT nextval('ticket_key_seq')")).scalar_one()
        return f"{self.prefix}-{n}"

    # ------------------------------------------------------------ protocol
    def create(self, ticket: dict, *, db: Session | None = None, actor_type: str = AuthorType.agent.value,
               actor_id: UUID | None = None) -> str:
        with resolve_session(db) as s:
            if not ticket.get("case_id") or not ticket.get("title"):
                raise TrackerError("ticket needs case_id and title")
            parent_id = None
            if ticket.get("parent"):
                parent_id = self._find(s, ticket["parent"]).id
            elif ticket.get("parent_id"):
                parent_id = UUID(str(ticket["parent_id"]))
            t = Ticket(
                case_id=UUID(str(ticket["case_id"])),
                prd_id=UUID(str(ticket["prd_id"])) if ticket.get("prd_id") else None,
                key=self.next_key(s),
                kind=TicketKind(ticket.get("kind") or TicketKind.task.value).value,
                title=str(ticket["title"])[:500],
                description=str(ticket.get("description") or ""),
                acceptance_criteria=list(ticket.get("acceptance_criteria") or []),
                status=TicketStatus(ticket.get("status") or TicketStatus.todo.value).value,
                assignee_id=UUID(str(ticket["assignee_id"])) if ticket.get("assignee_id") else None,
                parent_id=parent_id,
                prd_section=ticket.get("prd_section"),
            )
            s.add(t)
            s.flush()
            for link in ticket.get("links") or []:
                self.link(t.key, link["to"], link.get("kind") or "depends_on", db=s)
            data = {"ticket_id": str(t.id), "key": t.key, "kind": t.kind, "title": t.title, "status": t.status,
                    "prd_section": t.prd_section}
            audit.record(s, actor_type=actor_type, actor_id=actor_id, action="ticket.created", case_id=t.case_id,
                         payload=data)
            events.publish(s, t.case_id, "ticket.updated", {**data, "change": "created"})
            return t.key

    def update(self, key: str, *, db: Session | None = None, actor_type: str = AuthorType.agent.value,
               actor_id: UUID | None = None, comment: str | None = None, **fields) -> None:
        unknown = set(fields) - UPDATABLE
        if unknown:
            raise TrackerError(f"unsupported ticket fields: {sorted(unknown)}")
        with resolve_session(db) as s:
            t = self._find(s, key)
            before = {k: getattr(t, k) for k in fields}
            changes: dict[str, Any] = {}
            for k, v in fields.items():
                if k == "status":
                    v = TicketStatus(v).value
                elif k == "kind":
                    v = TicketKind(v).value
                elif k in ("assignee_id", "parent_id") and v is not None:
                    v = UUID(str(v)) if k == "assignee_id" else self._find(s, v).id
                if getattr(t, k) != v:
                    setattr(t, k, v)
                    changes[k] = {"from": _js(before[k]), "to": _js(v)}
            if comment:
                self._append_comment(t, comment, s, actor_id)
                changes.setdefault("comment", comment[:500])
            if not changes:
                return
            t.updated_at = datetime.now(UTC)
            s.flush()
            data = {"ticket_id": str(t.id), "key": t.key, "status": t.status, "changes": changes}
            audit.record(s, actor_type=actor_type, actor_id=actor_id, action="ticket.updated", case_id=t.case_id,
                         payload=data)
            events.publish(s, t.case_id, "ticket.updated", data)
            if "status" in changes:
                jobs.enqueue(s, "ticket_status_changed", case_id=t.case_id,
                             payload={"ticket_id": str(t.id), "from": changes["status"]["from"],
                                      "to": changes["status"]["to"]})

    def get(self, key, *, db: Session | None = None) -> dict:
        with resolve_session(db) as s:
            return ticket_dict(self._find(s, key), s)

    # ------------------------------------------------------------ extras (generic, adapter-replaceable)
    def link(self, from_key: str, to_key: str, kind: str, *, db: Session | None = None) -> None:
        if kind not in LINK_KINDS:
            raise TrackerError(f"link kind must be one of {sorted(LINK_KINDS)}")
        with resolve_session(db) as s:
            a, b = self._find(s, from_key), self._find(s, to_key)
            if a.id == b.id:
                raise TrackerError("cannot link a ticket to itself")
            if s.get(TicketLink, (a.id, b.id, kind)) is None:
                s.add(TicketLink(from_ticket_id=a.id, to_ticket_id=b.id, kind=kind))
                s.flush()
                events.publish(s, a.case_id, "ticket.updated", {"key": a.key, "change": "linked",
                                                                "kind": kind, "to": b.key})

    def comment(self, key: str, body: str, *, db: Session | None = None, actor_type: str = AuthorType.agent.value,
                actor_id: UUID | None = None) -> None:
        with resolve_session(db) as s:
            t = self._find(s, key)
            self._append_comment(t, body, s, actor_id)
            t.updated_at = datetime.now(UTC)
            s.flush()
            audit.record(s, actor_type=actor_type, actor_id=actor_id, action="ticket.commented", case_id=t.case_id,
                         payload={"ticket_id": str(t.id), "key": t.key, "comment": body[:1000]})
            events.publish(s, t.case_id, "ticket.updated", {"key": t.key, "change": "commented"})

    def list_for_case(self, case_id: UUID, *, db: Session | None = None) -> list[dict]:
        with resolve_session(db) as s:
            rows = s.execute(select(Ticket).where(Ticket.case_id == case_id).order_by(Ticket.created_at)).scalars()
            return [ticket_dict(t, s) for t in rows]

    @staticmethod
    def _append_comment(t: Ticket, body: str, db: Session, actor_id: UUID | None) -> None:
        who = "Resolve agent"
        if actor_id:
            u = db.get(User, actor_id)
            who = u.name if u else who
        stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        t.description = f"{t.description or ''}\n\n---\n**{who}** ({stamp}): {body}".strip()


def _js(v: Any) -> Any:
    if isinstance(v, UUID):
        return str(v)
    return v
