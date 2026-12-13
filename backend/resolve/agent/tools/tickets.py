"""Ticket tools (E-1, E-2): read delivery status, keep tickets truthful, link dependencies. Writes go through the
tracker adapter, which audits, publishes `ticket.updated` and enqueues `ticket_status_changed`."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.core.enums import TicketStatus, ToolTier
from resolve.core.models import Case, Ticket
from resolve.core.rbac import can_view_case
from resolve.integrations.tracker import TrackerError
from resolve.ownership.progress import ticket_counts
from resolve.ownership.sweeps import blocker_chain


class TicketStatusIn(BaseModel):
    case_id: UUID | None = Field(description="Another case (e.g. the primary of a duplicate); null = this case.")


@tool(name="get_ticket_status", tier=ToolTier.read, input_model=TicketStatusIn,
      description="List the case's tickets with status, assignee, acceptance criteria, links and blocker chains.")
def get_ticket_status(ctx: ToolContext, inp: TicketStatusIn) -> ToolResult:
    case = ctx.db.get(Case, inp.case_id) if inp.case_id else ctx.case
    if case is None or (inp.case_id and not can_view_case(ctx.acting_user, case)):
        raise ToolError("case not found")
    tickets = ctx.adapters.tracker.list_for_case(case.id, db=ctx.db)
    for t in tickets:
        if t["status"] == TicketStatus.blocked.value:
            row = ctx.db.get(Ticket, UUID(t["id"]))
            t["blocker_chain"] = [f"{b.key} ({b.status})" for b in blocker_chain(ctx.db, row)]
    return ToolResult(content={"case": f"CASE-{case.number}", "counts": ticket_counts(ctx.db, case.id),
                               "tickets": tickets})


class UpdateTicketIn(BaseModel):
    key: str = Field(description="Ticket key, e.g. RES-12.")
    status: TicketStatus | None
    assignee_id: UUID | None
    title: str | None
    comment: str | None = Field(description="Note appended to the ticket (why it changed).")


@tool(name="update_ticket", tier=ToolTier.ticket_write, input_model=UpdateTicketIn,
      description="Update a ticket of this case (status, assignee, title) with an optional comment.")
def update_ticket(ctx: ToolContext, inp: UpdateTicketIn) -> ToolResult:
    tracker = ctx.adapters.tracker
    try:
        current = tracker.get(inp.key, db=ctx.db)
        if current["case_id"] != str(ctx.case_id):
            raise ToolError(f"{inp.key} belongs to another case")
        fields = {k: v for k, v in {"status": inp.status.value if inp.status else None,
                                    "assignee_id": inp.assignee_id, "title": inp.title}.items() if v is not None}
        if not fields and not inp.comment:
            raise ToolError("nothing to update")
        tracker.update(inp.key, db=ctx.db, comment=inp.comment, **fields)
        return ToolResult(content=tracker.get(inp.key, db=ctx.db))
    except TrackerError as exc:
        raise ToolError(str(exc)) from exc


class LinkTicketsIn(BaseModel):
    from_key: str
    to_key: str
    kind: Literal["blocks", "depends_on", "relates"] = Field(
        description="from depends_on to = from waits for to; from blocks to = to waits for from.")


@tool(name="link_tickets", tier=ToolTier.ticket_write, input_model=LinkTicketsIn,
      description="Link two tickets (depends_on / blocks / relates) so blockers can be traced.")
def link_tickets(ctx: ToolContext, inp: LinkTicketsIn) -> ToolResult:
    tracker = ctx.adapters.tracker
    try:
        a, b = tracker.get(inp.from_key, db=ctx.db), tracker.get(inp.to_key, db=ctx.db)
        if str(ctx.case_id) not in (a["case_id"], b["case_id"]):
            raise ToolError("at least one ticket must belong to this case")
        tracker.link(inp.from_key, inp.to_key, inp.kind, db=ctx.db)
    except TrackerError as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult(content={"linked": f"{inp.from_key} {inp.kind} {inp.to_key}"})
