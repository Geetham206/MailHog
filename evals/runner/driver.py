"""Drive one case through the real agent on the eval stack: create it, wait for each agent turn, let the
persona answer the agent's questions, optionally decide approvals as the right roles, and snapshot the result."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Callable
from uuid import UUID

from sqlalchemy import select, update

from evals.runner.db import q, session_scope
from evals.runner.persona import Persona
from resolve.core import approvals
from resolve.core.models import Approval, Case, Job, User
from resolve.seed.demo.loaders import create_case, post_user_message

ACTIVE_JOB_TYPES = ("agent_turn", "approval_decided", "validation_run", "job_dead")


@dataclass
class Run:
    case_id: UUID
    number: int
    started: datetime
    rounds: int = 0
    persona: Persona | None = None
    events: list[str] = field(default_factory=list)
    timed_out: bool = False
    seconds: float = 0.0


def _user(db, email: str) -> User:
    return db.execute(select(User).where(User.email == email)).scalar_one()


def wait_idle(case_id: UUID, *, timeout_s: int, cancel_continuations: bool = False) -> bool:
    """True when no agent/approval/validation job for the case is pending (False on timeout).
    Scripted mode runs the case's due jobs in this process instead of waiting for the eval worker."""
    from evals.runner.mode import scripted
    if scripted():
        from evals.runner import inproc
        return inproc.drain(case_id, timeout_s=timeout_s)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if cancel_continuations:
            with session_scope() as db:
                db.execute(update(Job).where(Job.case_id == case_id, Job.status == "queued",
                                             Job.payload["trigger"].astext == "continue")
                           .values(status="dead", last_error="cancelled: eval step cap"))
        rows = q("SELECT count(*) AS n FROM jobs WHERE case_id = :c AND type = ANY(:t) "
                 "AND status IN ('queued','running','failed') AND run_at < now() + interval '10 minutes'",
                 c=case_id, t=list(ACTIVE_JOB_TYPES))
        if rows[0]["n"] == 0:
            time.sleep(2)  # let commits settle
            rows = q("SELECT count(*) AS n FROM jobs WHERE case_id = :c AND type = ANY(:t) "
                     "AND status IN ('queued','running','failed') AND run_at < now() + interval '10 minutes'",
                     c=case_id, t=list(ACTIVE_JOB_TYPES))
            if rows[0]["n"] == 0:
                return True
        time.sleep(4)
    return False


def open_questions_for(case_id: UUID, user_id: UUID) -> list[dict]:
    return [dict(r) for r in q("SELECT id, question FROM open_questions WHERE case_id = :c AND status = 'open' "
                                "AND asked_to_user_id = :u ORDER BY created_at", c=case_id, u=user_id)]


def last_agent_message(case_id: UUID) -> str:
    rows = q("SELECT body FROM messages WHERE case_id = :c AND author_type = 'agent' ORDER BY created_at DESC "
             "LIMIT 1", c=case_id)
    return rows[0]["body"] if rows else ""


def pending_approvals(case_id: UUID) -> list[dict]:
    return [dict(r) for r in q("SELECT id, group_id, subject_type, required_role, payload FROM approvals "
                                "WHERE case_id = :c AND status = 'pending' ORDER BY created_at", c=case_id)]


def decide_pending(case_id: UUID, policy: Callable[[dict], str | None]) -> int:
    """policy(approval_row) → 'approve' | 'reject' | None (leave pending). Decides as a user of the row's role."""
    n = 0
    for a in pending_approvals(case_id):
        decision = policy(a)
        if not decision:
            continue
        with session_scope() as db:
            approver = db.execute(select(User).where(User.role == a["required_role"], User.is_active.is_(True))
                                  .order_by(User.email)).scalars().first()
            approvals.decide(db, a["id"], approver, decision, f"eval runner: {decision}")
        n += 1
    return n


def run_case(*, requester: str, text: str, persona: Persona | None = None, max_rounds: int = 4,
             approve: Callable[[dict], str | None] | None = None, turn_timeout_s: int = 1200,
             stop: Callable[[dict], bool] | None = None, cancel_continuations: bool = False,
             extra_messages: list[tuple[str, str]] | None = None,
             script: Callable[[UUID], list] | None = None) -> Run:
    """script(case_id) -> agent steps, used in scripted mode (registered before the first turn runs)."""
    from evals.runner.mode import scripted
    t0 = time.time()
    with session_scope() as db:
        req = _user(db, requester)
        case, _ = create_case(db, req, text, source="eval")
        run = Run(case_id=case.id, number=case.number, started=datetime.now(UTC), persona=persona)
        req_id = req.id
    if scripted() and script is not None:
        from evals.runner.scripted import active
        active().script(run.case_id, script(run.case_id))
    pending_extra = list(extra_messages or [])
    while True:
        if not wait_idle(run.case_id, timeout_s=turn_timeout_s, cancel_continuations=cancel_continuations):
            run.timed_out = True
            run.events.append("timeout")
            break
        state = snapshot(run.case_id)
        if stop and stop(state):
            run.events.append("stop condition")
            break
        if approve and pending_approvals(run.case_id):
            if decide_pending(run.case_id, approve):
                run.events.append("approvals decided")
                continue
        qs = open_questions_for(run.case_id, req_id)
        if qs and persona and run.rounds < max_rounds:
            reply = persona.answer(last_agent_message(run.case_id), [x["question"] for x in qs])
            with session_scope() as db:
                post_user_message(db, db.get(Case, run.case_id), db.get(User, req_id), reply)
            run.rounds += 1
            run.events.append(f"answered {len(qs)} question(s)")
            continue
        if pending_extra:
            email, body = pending_extra.pop(0)
            with session_scope() as db:
                post_user_message(db, db.get(Case, run.case_id), _user(db, email), body)
            run.events.append(f"extra message from {email}")
            continue
        break
    run.seconds = round(time.time() - t0, 1)
    return run


def snapshot(case_id: UUID) -> dict:
    c = q("SELECT number, status, type, cost_usd, tokens_used, sufficiency_score, duplicate_of_id FROM cases "
          "WHERE id = :c", c=case_id)[0]
    return {
        "case": dict(c),
        "classifications": [dict(r) for r in q(
            "SELECT version, label, confidence, rationale, alternatives, created_by FROM classifications "
            "WHERE case_id = :c ORDER BY version", c=case_id)],
        "facts": [dict(r) for r in q("SELECT key, value, source, superseded_by_id FROM facts WHERE case_id = :c "
                                     "ORDER BY created_at", c=case_id)],
        "questions": [dict(r) for r in q("SELECT question, why, status, blocking, asked_to_user_id FROM open_questions "
                                         "WHERE case_id = :c ORDER BY created_at", c=case_id)],
        "assumptions": [dict(r) for r in q("SELECT statement, status FROM assumptions WHERE case_id = :c", c=case_id)],
        "hypotheses": [dict(r) for r in q("SELECT statement, status, confidence FROM hypotheses WHERE case_id = :c "
                                          "ORDER BY created_at", c=case_id)],
        "evidence": [dict(r) for r in q("SELECT kind, summary FROM evidence WHERE case_id = :c ORDER BY created_at",
                                        c=case_id)],
        "fix_attempts": [dict(r) for r in q(
            "SELECT attempt_no, branch, result, failure_analysis, refuted_assumption, pr_url, test_output, diff "
            "FROM fix_attempts WHERE case_id = :c ORDER BY attempt_no", c=case_id)],
        "escalations": [dict(r) for r in q("SELECT to_role, report_markdown, status FROM escalations "
                                           "WHERE case_id = :c", c=case_id)],
        "approvals": [dict(r) for r in q("SELECT subject_type, required_role, status, payload FROM approvals "
                                         "WHERE case_id = :c ORDER BY created_at", c=case_id)],
        "tool_calls": [dict(r) for r in q("SELECT tool_name, status, input, output_summary, created_at FROM tool_calls "
                                          "WHERE case_id = :c ORDER BY created_at", c=case_id)],
        "messages": [dict(r) for r in q("SELECT author_type, body, meta FROM messages WHERE case_id = :c "
                                        "ORDER BY created_at", c=case_id)],
        "tickets": [dict(r) for r in q("SELECT key, kind, title FROM tickets WHERE case_id = :c", c=case_id)],
        "llm": [dict(r) for r in q("SELECT purpose, latency_ms, input_tokens, output_tokens, cache_read_tokens, "
                                   "cache_write_tokens, cost_usd, status FROM llm_calls WHERE case_id = :c",
                                   c=case_id)],
        "prd": [dict(r) for r in q("SELECT p.id, p.current_version, p.status, v.content FROM prds p JOIN prd_versions v "
                                   "ON v.prd_id = p.id AND v.version = p.current_version WHERE p.case_id = :c",
                                   c=case_id)],
    }


def tool_names(state: dict, status: str | None = "ok") -> list[str]:
    return [t["tool_name"] for t in state["tool_calls"] if status is None or t["status"] in (status, "needs_approval")]
