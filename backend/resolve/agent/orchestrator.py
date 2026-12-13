"""Agent orchestrator loop (T-2, T-3, T-4, T-8, T-10).

One `agent_turn` job = one agent turn on one case:

    acquire per-case advisory lock (one active turn per case; a second job re-queues itself)
    resume from checkpoint, or build system + first message from the context builder
    loop: llm.complete(purpose by case status) → run tool_use blocks (parallel, registry/Policy Gate)
          → return all tool_results in one user message → checkpoint
    stop on end_turn, a tool's end_turn, refusal, budget breach, or AGENT_MAX_STEPS_PER_JOB
    persist the final agent message, publish it, refresh the rolling summary at milestones

The model chooses what to do (including status changes via `set_case_status`); there is no
type-based routing here. Python only enforces budgets, limits and safety.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text

from resolve.agent import context as ctxb
from resolve.agent import registry
from resolve.agent.common import post_message, transition_if_allowed
from resolve.agent.escalation_report import create_escalation
from resolve.core import audit, events, jobs, llm
from resolve.core.db import engine, session_scope
from resolve.core.enums import AuthorType, CaseStatus, Role
from resolve.core.jobs import JobContext
from resolve.core.logging import get_logger
from resolve.core.models import Case, Message, User
from resolve.core.settings import get_settings

log = get_logger(__name__)

LOCK_NAMESPACE = 7002
LOCK_WAIT_S = 20
REQUEUE_DELAY_S = 15
MAX_REQUEUES = 60
MAX_CONTINUATIONS = 2
BUDGET_WARN_FRACTION = 0.8

FIX_STATUSES = {CaseStatus.fixing.value}
INVESTIGATION_STATUSES = {CaseStatus.investigating.value, CaseStatus.escalated.value}


def purpose_for(status: str) -> tuple[str, int]:
    if status in FIX_STATUSES:
        return "fix", 64000
    if status in INVESTIGATION_STATUSES:
        return "investigation", 16000
    return "conversation", 16000


class CaseLock:
    """Session-level Postgres advisory lock on a dedicated connection (released explicitly)."""

    def __init__(self, case_id: UUID):
        self.case_id = str(case_id)
        self.conn = None

    def acquire(self, wait_s: float = LOCK_WAIT_S) -> bool:
        import time

        self.conn = engine.connect()
        deadline = time.monotonic() + wait_s
        while True:
            got = self.conn.execute(text("SELECT pg_try_advisory_lock(:ns, hashtext(:k))"),
                                    {"ns": LOCK_NAMESPACE, "k": self.case_id}).scalar()
            self.conn.commit()
            if got:
                return True
            if time.monotonic() >= deadline:
                self.release()
                return False
            time.sleep(1.0)

    def release(self) -> None:
        if self.conn is None:
            return
        try:
            self.conn.execute(text("SELECT pg_advisory_unlock(:ns, hashtext(:k))"),
                              {"ns": LOCK_NAMESPACE, "k": self.case_id})
            self.conn.commit()
        except Exception:  # noqa: BLE001
            log.exception("advisory unlock failed")
        finally:
            self.conn.close()
            self.conn = None


def _requeue(job_ctx: JobContext) -> None:
    payload = dict(job_ctx.job.payload or {})
    n = int(payload.get("_requeues", 0)) + 1
    if n > MAX_REQUEUES:
        raise jobs.NonRetryableJobError("case stayed locked by another agent turn for too long")
    payload["_requeues"] = n
    with session_scope() as db:
        jobs.enqueue(db, "agent_turn", case_id=job_ctx.job.case_id, payload=payload,
                     run_at=datetime.now(UTC) + timedelta(seconds=REQUEUE_DELAY_S))
    log.info("case busy; agent_turn re-queued", extra={"requeues": n})


def _acting_user_id(db, case: Case, trigger: dict) -> UUID:
    mid = trigger.get("message_id")
    if mid:
        msg = db.get(Message, UUID(str(mid)))
        if msg is not None and msg.author_id:
            return msg.author_id
    uid = trigger.get("acting_user_id")
    if uid and db.get(User, UUID(str(uid))):
        return UUID(str(uid))
    return case.requester_id


def _system_note(texts: list[str]) -> dict:
    return {"role": "system", "content": "\n".join(f"- {t}" for t in texts)}


def run_agent_turn(job_ctx: JobContext) -> None:
    case_id = job_ctx.job.case_id
    if case_id is None:
        raise jobs.NonRetryableJobError("agent_turn needs a case_id")
    lock = CaseLock(case_id)
    if not lock.acquire():
        _requeue(job_ctx)
        return
    try:
        _run_locked(job_ctx, case_id)
    finally:
        lock.release()


def _cost_alert_once(db, case: Case, cost: float, budget: float) -> None:
    """S4 hardening (T-10): notify engineering leads once per case when spend crosses the alert fraction."""
    from sqlalchemy import exists, select

    from resolve.agent.common import notify_role
    from resolve.core.models import AuditEvent

    done = db.execute(select(exists().where(AuditEvent.case_id == case.id,
                                            AuditEvent.action == "case.cost_alert"))).scalar()
    if done:
        return
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="case.cost_alert", case_id=case.id,
                 payload={"cost_usd": round(cost, 4), "budget_usd": budget})
    notify_role(db, Role.eng_lead, title=f"CASE-{case.number} has used {cost / budget:.0%} of its LLM budget",
                body=(f"CASE-{case.number} “{case.title}” has spent ${cost:.2f} of its ${budget:.2f} budget. "
                      "The agent has been told to wrap up or escalate; at 100 % only escalation, questions and "
                      "messages are allowed. Raise CASE_COST_BUDGET_USD if this case needs more."),
                case_id=case.id, email=False)


def _run_locked(job_ctx: JobContext, case_id: UUID) -> None:
    s = get_settings()
    job_id = job_ctx.job.id
    cp = job_ctx.checkpoint or {}
    if cp.get("completed"):
        log.info("agent turn already completed (checkpoint); nothing to do")
        return
    trigger = dict(job_ctx.job.payload or {})
    trigger.pop("_requeues", None)

    with session_scope() as db:
        case = db.get(Case, case_id)
        if case is None:
            raise jobs.NonRetryableJobError(f"case {case_id} not found")
        if case.status == CaseStatus.new.value:
            transition_if_allowed(db, case, CaseStatus.gathering, actor_type=AuthorType.system.value,
                                  reason="agent picked up the new case")
        msg_count_start = db.execute(select(func.count()).select_from(Message)
                                     .where(Message.case_id == case_id)).scalar() or 0
        if cp.get("transcript"):
            system = cp["system"]
            messages = cp["transcript"]
            step = int(cp.get("step", 0))
            acting_user_id = UUID(cp["acting_user_id"])
            warned = bool(cp.get("budget_warned"))
            msg_count_start = int(cp.get("msg_count_start", msg_count_start))
            log.info("resuming agent turn from checkpoint", extra={"step": step})
        else:
            system = ctxb.build_system(case)
            messages = ctxb.build_initial_messages(db, case, trigger)
            step = 0
            acting_user_id = _acting_user_id(db, case, trigger)
            warned = False
        tools = registry.tools_for(Role.requester, case)
        status_at_start = case.status

    budget = float(s.case_cost_budget_usd)
    max_steps = int(s.agent_max_steps_per_job)
    turn = registry.TurnState()
    final_text: str | None = None
    stop_reason = "end_turn"
    refusal: str | None = None

    def checkpoint() -> None:
        job_ctx.save_checkpoint({"transcript": messages, "system": system, "step": step,
                                 "acting_user_id": str(acting_user_id), "budget_warned": warned,
                                 "msg_count_start": msg_count_start, "trigger": trigger})

    while True:
        if step >= max_steps:
            stop_reason = "max_steps"
            break
        with session_scope() as db:
            case = db.get(Case, case_id)
            cost = float(case.cost_usd or 0)
            status = case.status
            if budget > 0 and cost >= float(s.case_cost_alert_fraction) * budget:
                _cost_alert_once(db, case, cost, budget)
            # Live progress for the UI ("agent is working…"); delivered on commit (S4).
            events.publish(db, case_id, "agent.progress",
                           {"text": f"Thinking (step {step + 1})…", "phase": "thinking", "step": step + 1})
        turn.steps_used = step
        turn.cost_used_usd = cost

        notes: list[str] = []
        if cost >= budget and budget > 0:
            notes.append(f"BUDGET EXHAUSTED (${cost:.2f} of ${budget:.2f}). Only escalate, ask_user and "
                         "post_message are allowed now. Wrap up: tell the requester where things stand and "
                         "escalate with a summary if the case is unresolved.")
        elif not warned and budget > 0 and cost >= BUDGET_WARN_FRACTION * budget:
            warned = True
            notes.append(f"Budget warning: ${cost:.2f} of the ${budget:.2f} case budget is used. Wrap up "
                         "efficiently or escalate with what you have.")
        if notes:
            if messages[-1].get("role") == "system":  # a note queued after the last tool batch, not yet sent
                messages[-1] = _system_note([*messages[-1]["content"].lstrip("- ").split("\n- "), *notes])
            elif messages[-1].get("role") == "user":
                messages.append(_system_note(notes))

        purpose, max_tokens = purpose_for(status)
        msg = llm.complete(purpose=purpose, system=system, messages=messages, tools=tools, case_id=case_id,
                           job_id=job_id, max_tokens=max_tokens)
        step += 1
        blocks = llm.dump_blocks(msg.content)
        if llm.is_refusal(msg):
            refusal = llm.refusal_category(msg) or "unspecified"
            stop_reason = "refusal"
            break
        messages.append({"role": "assistant", "content": llm.replayable_blocks(blocks)})

        if msg.stop_reason == "pause_turn":
            checkpoint()
            continue
        tool_uses = llm.executable_tool_uses(blocks)
        if not tool_uses:
            cut = max([i for i, b in enumerate(blocks) if b.get("type") == "fallback"], default=-1)
            final_text = llm.text_of(blocks[cut + 1:]) or None
            stop_reason = str(msg.stop_reason)
            break

        if msg.stop_reason == "max_tokens":
            # Tool inputs may be cut off mid-way: never run them; ask for a smaller call instead.
            results = [{"type": "tool_result", "tool_use_id": tu["id"], "is_error": True,
                        "content": "Your response hit max_tokens and this tool input may be truncated; it was "
                                   "not run. Re-issue the call with a smaller input."} for tu in tool_uses]
            messages.append({"role": "user", "content": results})
            checkpoint()
            continue

        outcomes = registry.execute_batch(case_id=case_id, job_id=job_id, acting_user_id=acting_user_id,
                                          tool_uses=tool_uses, turn=turn)
        results = [{"type": "tool_result", "tool_use_id": o.tool_use_id, "content": o.model_text,
                    "is_error": bool(o.result.is_error)} for o in outcomes]
        messages.append({"role": "user", "content": results})
        ended = [o for o in outcomes if o.result.end_turn and not o.result.is_error]

        if not ended and "new_information" in turn.notes:
            with turn.lock:
                turn.notes.discard("new_information")
            messages.append(_system_note(["New information recorded — re-check whether the classification "
                                          "still holds (call classify again only if it changed)."]))
        checkpoint()
        if ended:
            stop_reason = f"tool_end_turn:{ended[0].name}"
            break

    _finish(job_ctx, case_id, trigger, final_text=final_text, stop_reason=stop_reason, refusal=refusal,
            turn=turn, msg_count_start=msg_count_start, status_at_start=status_at_start, step=step)


def _finish(job_ctx: JobContext, case_id: UUID, trigger: dict, *, final_text: str | None, stop_reason: str,
            refusal: str | None, turn: registry.TurnState, msg_count_start: int, status_at_start: str,
            step: int) -> None:
    job_id = job_ctx.job.id
    with session_scope() as db:
        case = db.get(Case, case_id)
        if refusal is not None:
            create_escalation(
                db, case, to_role=Role.eng_lead,
                summary=f"The AI model declined to continue this case (refusal category: {refusal}). "
                        "A person needs to review it.",
                recommended_next_step="Review the case conversation and continue the work manually.",
                actor_type=AuthorType.system,
                requester_message="I can't continue with this case myself, so I've passed it to the "
                                  "engineering lead with everything gathered so far. They'll follow up here.",
                extra={"refusal_category": refusal},
            )
        elif final_text:
            post_message(db, case, final_text, meta={"job_id": str(job_id), "stop_reason": stop_reason})
        if stop_reason == "max_steps":
            n = int(trigger.get("_continuation", 0))
            if n < MAX_CONTINUATIONS:
                jobs.enqueue(db, "agent_turn", case_id=case_id,
                             payload={"trigger": "continue", "_continuation": n + 1,
                                      "note": "the previous turn reached the step limit; continue the work"},
                             idempotency_key=f"continue:{job_id}")
            else:
                post_message(db, case, "I've paused my work on this case after a long stretch of steps. I'll "
                                       "pick it up again on the next update, or a teammate can step in.",
                             author_type=AuthorType.agent, meta={"stop_reason": "max_steps"})
        audit.record(db, actor_type=AuthorType.agent.value, actor_id=None, action="agent.turn_finished",
                     case_id=case_id, payload={"job_id": str(job_id), "steps": step, "stop_reason": stop_reason,
                                               "trigger": trigger.get("trigger")})
        events.publish(db, case_id, "agent.progress", {"text": f"turn finished ({stop_reason})", "phase": "finished"})

        # Rolling summary at milestones: classification/status change, or every 10 messages.
        msg_count = db.execute(select(func.count()).select_from(Message).where(Message.case_id == case_id)).scalar()
        milestone = (
            bool({"classification_changed", "status_changed"} & turn.notes)
            or case.status != status_at_start
            or (msg_count or 0) // 10 > msg_count_start // 10
            or not case.summary
        )
    job_ctx.save_checkpoint({"completed": True, "stop_reason": stop_reason})
    if milestone:
        with session_scope() as db:
            case = db.get(Case, case_id)
            ctxb.summarize_case(db, case, job_id=job_id)
