"""Ownership tools (E-0…E-8): follow-ups routed by user/role, notifications, progress updates, validation
requests and reopening. The scheduler sweeps do the routine chasing; these tools are for the agent's own calls.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from resolve.agent.common import notify_users
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.core import jobs
from resolve.core.enums import AuthorType, CaseStatus, FollowUpKind, Role, ToolTier, ValidationKind
from resolve.core.models import User
from resolve.ownership import followups, validation
from resolve.ownership.progress import post_progress


class ScheduleFollowUpIn(BaseModel):
    user_id: UUID | None = Field(description="Who should act (see 'People on this case'); or give role.")
    role: Role | None = Field(description="Route to someone in this role when the person is not known.")
    kind: FollowUpKind
    reason: str = Field(description="The concrete ask, in words the recipient understands without context.")
    at: datetime | None = Field(description="When to send the first reminder (ISO, UTC); null = in 24 hours.")


@tool(name="schedule_follow_up", tier=ToolTier.case_write, input_model=ScheduleFollowUpIn,
      description="Schedule a follow-up with a person or role. The scheduler sends it with an escalating cadence "
                  "(reminder → nudge → manager role), respecting quiet hours for email, and hands the case back to you "
                  "if it stays unanswered.")
def schedule_follow_up(ctx: ToolContext, inp: ScheduleFollowUpIn) -> ToolResult:
    if not inp.user_id and not inp.role:
        raise ToolError("give user_id or role")
    if inp.user_id and ctx.db.get(User, inp.user_id) is None:
        raise ToolError("user_id not found")
    at = inp.at
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    if at is not None and at > datetime.now(UTC) + timedelta(days=60):
        raise ToolError("follow-ups can be scheduled at most 60 days ahead")
    try:
        f = followups.schedule(ctx.db, case_id=ctx.case_id, target_user_id=inp.user_id, role=inp.role,
                               kind=inp.kind, reason=inp.reason.strip(), at=at)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult(content=followups.follow_up_dict(ctx.db, f))


class NotifyIn(BaseModel):
    user_id: UUID
    title: str
    body: str
    email: bool = Field(description="Also email (deferred during 21:00–08:00 IST quiet hours).")


@tool(name="notify", tier=ToolTier.notify, input_model=NotifyIn,
      description="Send an in-app notification (optionally email) to one person about this case.")
def notify(ctx: ToolContext, inp: NotifyIn) -> ToolResult:
    u = ctx.db.get(User, inp.user_id)
    if u is None or not u.is_active:
        raise ToolError("user not found or inactive")
    notify_users(ctx.db, [u.id], title=inp.title.strip()[:300], body=inp.body.strip(), case_id=ctx.case_id,
                 email=inp.email)
    ctx.audit("notification.sent_by_agent", {"user_id": str(u.id), "title": inp.title[:200], "email": inp.email})
    return ToolResult(content={"notified": f"{u.name} ({u.role})", "email": inp.email})


class ProgressIn(BaseModel):
    text: str = Field(description="Plain-language milestone update for the requester (no jargon).")
    email: bool = Field(description="Also email the requester (use for important milestones only).")


@tool(name="post_progress_update", tier=ToolTier.notify, input_model=ProgressIn,
      description="Post a milestone progress update to the requester (case message + notification).")
def post_progress_update(ctx: ToolContext, inp: ProgressIn) -> ToolResult:
    post_progress(ctx.db, ctx.case, inp.text.strip(), email=inp.email, milestone="agent", actor_type=AuthorType.agent)
    return ToolResult(content={"posted": True})


class RequestValidationIn(BaseModel):
    kind: ValidationKind
    reason: str = Field(description="Why this check now.")


@tool(name="request_validation", tier=ToolTier.case_write, input_model=RequestValidationIn,
      description="Queue a validation: repro_rerun (unit + acceptance on merged main), metric_check (PRD success "
                  "metric SQL vs target), or requester_confirmation (ask the requester). The case moves to "
                  "validating when it runs; a failure reopens it.")
def request_validation(ctx: ToolContext, inp: RequestValidationIn) -> ToolResult:
    case = ctx.case
    if case.status in (CaseStatus.closed.value, CaseStatus.new.value, CaseStatus.gathering.value):
        raise ToolError(f"nothing to validate while the case is {case.status}")
    job_id = jobs.enqueue(ctx.db, "validation_run", case_id=case.id,
                          payload={"case_id": str(case.id), "kind": inp.kind.value, "reason": inp.reason,
                                   "requested_by": "agent"},
                          idempotency_key=f"validation:{inp.kind.value}:{case.id}:agent:{ctx.tool_call_id}")
    ctx.audit("validation.requested", {"kind": inp.kind.value, "reason": inp.reason, "job_id": str(job_id)})
    return ToolResult(content={"queued": True, "job_id": str(job_id), "kind": inp.kind.value})


class ReopenIn(BaseModel):
    reason: str = Field(description="What is wrong with the outcome, with evidence ids.")
    evidence_ids: list[UUID]


@tool(name="reopen_case", tier=ToolTier.case_write, input_model=ReopenIn,
      description="Reopen a validating/resolved/closed case with concrete evidence that the outcome is wrong. Starts "
                  "a new investigation turn with the earlier attempt as context.")
def reopen_case(ctx: ToolContext, inp: ReopenIn) -> ToolResult:
    case = ctx.case
    ok = validation.reopen(ctx.db, case, reason=inp.reason, evidence={"evidence_ids": [str(e) for e in inp.evidence_ids]},
                           actor_type=AuthorType.agent.value)
    if not ok:
        raise ToolError(f"cannot reopen from {case.status}; reopening applies to validating, resolved or closed cases")
    ctx.turn.note("status_changed")
    return ToolResult(content={"status": case.status}, end_turn=True)


class ConfirmationIn(BaseModel):
    resolved: bool
    quote: str = Field(description="The requester's words from the conversation.")
    outcome: Literal["confirmed", "not_confirmed"]


@tool(name="record_requester_confirmation", tier=ToolTier.case_write, input_model=ConfirmationIn,
      description="Record the requester's answer to 'is it correct now?' given in chat. Yes → passes validation "
                  "and closes; no → reopens the case.")
def record_requester_confirmation(ctx: ToolContext, inp: ConfirmationIn) -> ToolResult:
    if inp.resolved != (inp.outcome == "confirmed"):
        raise ToolError("resolved and outcome disagree; re-read the requester's answer")
    case = ctx.case
    res = validation.record_confirmation(ctx.db, case, resolved=inp.resolved, comment=inp.quote,
                                         user_id=case.requester_id, actor_type=AuthorType.agent.value)
    ctx.turn.note("status_changed")
    return ToolResult(content=res, end_turn=not inp.resolved)
