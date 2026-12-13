"""Job handlers owned by Session 2: `agent_turn`, `approval_decided`, `job_dead`."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from resolve.agent import approval_actions, registry
from resolve.agent.escalation_report import create_escalation
from resolve.agent.orchestrator import run_agent_turn
from resolve.core import approvals, audit, jobs
from resolve.core.enums import AuthorType, Role
from resolve.core.jobs import JobContext, job_handler
from resolve.core.logging import get_logger
from resolve.core.models import Approval, Case, Job

log = get_logger("resolve.worker.agent")

approval_actions.register_all()
_tools = registry.load_tools()
log.info("agent tool registry loaded",
         extra={"tool_count": len(_tools),
                "tools": {n: registry.effective_tier(t).value for n, t in sorted(_tools.items())}})


@job_handler("agent_turn")
def agent_turn(ctx: JobContext) -> None:
    run_agent_turn(ctx)


@job_handler("approval_decided")
def approval_decided(ctx: JobContext) -> None:
    payload = ctx.job.payload or {}
    group_id = UUID(str(payload["group_id"]))
    with ctx.session() as db:
        rows = db.execute(select(Approval).where(Approval.group_id == group_id)).scalars().all()
        if not rows:
            raise jobs.NonRetryableJobError(f"approval group {group_id} not found")
        first = rows[0]
        case = db.get(Case, first.case_id)
        outcome = approvals.group_outcome(db, group_id)
        if outcome == "pending":
            log.info("approval group still pending; nothing to do", extra={"group_id": str(group_id)})
            return
        action = approvals.get_approval_action(first.subject_type)
        result: dict | None = None
        if action is not None:
            result = action(db, group_id, outcome, first.payload or {}, case) or {}
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.action_executed",
                     case_id=case.id, payload={"group_id": str(group_id), "subject_type": first.subject_type,
                                               "outcome": outcome, "result": result})
        jobs.enqueue(
            db, "agent_turn", case_id=case.id,
            payload={"trigger": "resume", "group_id": str(group_id), "subject_type": first.subject_type,
                     "outcome": outcome, "decisions": approval_actions.group_comments(db, group_id),
                     "action_result": result,
                     "approval_payload": {k: v for k, v in (first.payload or {}).items() if k != "tool_call_id"}},
            idempotency_key=f"resume:{group_id}",
        )


@job_handler("job_dead")
def job_dead(ctx: JobContext) -> None:
    payload = ctx.job.payload or {}
    with ctx.session() as db:
        dead = db.get(Job, UUID(str(payload["job_id"]))) if payload.get("job_id") else None
        case_id = (dead.case_id if dead else None) or ctx.job.case_id
        if case_id is None:
            log.error("dead job without a case", extra={"dead_job_id": payload.get("job_id")})
            return
        case = db.get(Case, case_id)
        cp = (dead.checkpoint or {}) if dead else {}
        last_assistant = ""
        for m in reversed(cp.get("transcript") or []):
            if m.get("role") == "assistant":
                last_assistant = " ".join(b.get("text", "") for b in m.get("content") or [] if b.get("type") == "text")
                if last_assistant:
                    break
        error = (dead.last_error or "")[-3000:] if dead else "unknown error"
        create_escalation(
            db, case, to_role=Role.eng_lead,
            summary=(f"The platform could not complete an automated {dead.type if dead else 'job'} for this case "
                     f"after {dead.attempts if dead else '?'} attempts. Last checkpoint: step {cp.get('step', '-')}"
                     f"{'; last agent note: ' + last_assistant[:500] if last_assistant else ''}."),
            recommended_next_step="Check the error below, fix the cause, then re-run the agent on this case or "
                                  "continue the work manually.",
            actor_type=AuthorType.system,
            requester_message=("Sorry — I ran into a technical problem while working on your case and couldn't "
                               "finish. I've passed it to the engineering lead with everything gathered so far; "
                               "they'll follow up here."),
            extra={"error": error, "dead_job_id": str(dead.id) if dead else None},
        )
