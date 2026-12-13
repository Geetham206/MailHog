"""Conversation and Case Understanding tools (A-1…A-8).

There is no questionnaire here: the agent decides what to ask. These tools only keep the understanding
(facts, questions, assumptions, sufficiency) honest — e.g. `ask_user` refuses questions the case already
answers (redundancy guard) and facts are superseded, never overwritten.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from resolve.agent.common import notify_users, post_message, users_with_role
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.core import case_state
from resolve.core.enums import (
    AssumptionStatus,
    AuthorType,
    CaseStatus,
    FactSource,
    QuestionStatus,
    Role,
    ToolTier,
)
from resolve.core.models import Assumption, Fact, OpenQuestion, User
from resolve.knowledge.embed import embed

REDUNDANCY_THRESHOLD = 0.85


def _understanding_changed(ctx: ToolContext, what: str) -> None:
    ctx.emit("understanding.updated", {"what": what})


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _active_fact(ctx: ToolContext, key: str) -> Fact | None:
    return ctx.db.execute(
        select(Fact).where(Fact.case_id == ctx.case_id, Fact.key == key, Fact.superseded_by_id.is_(None))
        .order_by(Fact.created_at.desc()).limit(1)
    ).scalar_one_or_none()


# ---------------------------------------------------------------- facts
class RecordFactIn(BaseModel):
    key: str = Field(description="Stable snake_case key, e.g. affected_metric, example_date, team, "
                                 "expected_value, reported_value, time_window.")
    value: str = Field(description="The fact, stated concretely.")
    source: FactSource = Field(description="user (the requester said it), tool (an investigation tool "
                                           "showed it), knowledge (a document/rule says it), agent_inference.")
    confidence: float = Field(ge=0, le=1, description="0–1.")
    evidence_id: UUID | None = Field(description="Evidence row backing this fact, if any.")
    supersedes_fact_id: UUID | None = Field(description="Fact this one replaces, if any.")


@tool(name="record_fact", tier=ToolTier.case_write, input_model=RecordFactIn,
      description="Record a fact in the Case Understanding with its source and confidence. If the key already "
                  "has a different value, the old fact is kept and explicitly superseded; contradicting a fact "
                  "the requester stated also opens a question challenging it.")
def record_fact(ctx: ToolContext, inp: RecordFactIn) -> ToolResult:
    key = inp.key.strip().lower().replace(" ", "_")[:80]
    previous = ctx.db.get(Fact, inp.supersedes_fact_id) if inp.supersedes_fact_id else _active_fact(ctx, key)
    if previous is not None and previous.case_id != ctx.case_id:
        raise ToolError("supersedes_fact_id belongs to another case")
    if previous is not None and previous.superseded_by_id is None and previous.value.strip() == inp.value.strip():
        return ToolResult(content={"fact_id": str(previous.id), "status": "unchanged",
                                   "note": "the same fact is already recorded"})
    fact = Fact(case_id=ctx.case_id, key=key, value=inp.value, source=inp.source.value, confidence=inp.confidence,
                evidence_id=inp.evidence_id)
    ctx.db.add(fact)
    ctx.db.flush()
    out: dict = {"fact_id": str(fact.id), "status": "recorded"}
    if previous is not None and previous.superseded_by_id is None:
        previous.superseded_by_id = fact.id
        out["superseded_fact_id"] = str(previous.id)
        out["previous_value"] = previous.value
        if previous.source == FactSource.user.value and inp.source != FactSource.user:
            q = OpenQuestion(case_id=ctx.case_id, blocking=False, status=QuestionStatus.open.value,
                             question=(f"Earlier you said {key} = “{previous.value}”, but {inp.source.value} "
                                       f"evidence shows “{inp.value}”. Which is correct?"),
                             why="A requester statement contradicts tool/knowledge evidence; resolve before "
                                 "relying on either.")
            ctx.db.add(q)
            ctx.db.flush()
            out["challenge_question_id"] = str(q.id)
            out["note"] = ("This contradicts something the requester said; a challenge question was opened. "
                           "Put the evidence to the requester when you next ask.")
    ctx.db.flush()
    ctx.turn.note("new_information")
    _understanding_changed(ctx, "fact")
    return ToolResult(content=out)


# ---------------------------------------------------------------- assumptions
class RecordAssumptionIn(BaseModel):
    statement: str = Field(description="An assumption you are making (or explicitly NOT making) that should "
                                       "be verified.")


@tool(name="record_assumption", tier=ToolTier.case_write, input_model=RecordAssumptionIn,
      description="Record an assumption (status unverified) so it is visible and can be confirmed or rejected.")
def record_assumption(ctx: ToolContext, inp: RecordAssumptionIn) -> ToolResult:
    a = Assumption(case_id=ctx.case_id, statement=inp.statement, status=AssumptionStatus.unverified.value)
    ctx.db.add(a)
    ctx.db.flush()
    _understanding_changed(ctx, "assumption")
    return ToolResult(content={"assumption_id": str(a.id), "status": a.status})


class UpdateAssumptionIn(BaseModel):
    id: UUID
    status: AssumptionStatus
    evidence_id: UUID | None = Field(description="Evidence that confirms/rejects it.")


@tool(name="update_assumption", tier=ToolTier.case_write, input_model=UpdateAssumptionIn,
      description="Confirm or reject an assumption, citing evidence.")
def update_assumption(ctx: ToolContext, inp: UpdateAssumptionIn) -> ToolResult:
    a = ctx.db.get(Assumption, inp.id)
    if a is None or a.case_id != ctx.case_id:
        raise ToolError("assumption not found on this case")
    a.status = inp.status.value
    if inp.evidence_id:
        a.evidence_id = inp.evidence_id
    ctx.db.flush()
    ctx.turn.note("new_information")
    _understanding_changed(ctx, "assumption")
    return ToolResult(content={"assumption_id": str(a.id), "status": a.status})


# ---------------------------------------------------------------- questions
class AddQuestionIn(BaseModel):
    question: str
    why: str = Field(description="Why the answer matters for the next action.")
    blocking: bool = Field(description="True if work cannot proceed without the answer.")
    ask_to_role: Role | None = Field(description="Route to someone in this role (e.g. a doc owner) instead "
                                                 "of the requester; they get a notification.")
    ask_to_user_id: UUID | None = Field(description="Route to a specific user.")


@tool(name="add_open_question", tier=ToolTier.case_write, input_model=AddQuestionIn,
      description="Track an open question. Optionally route it to a role or user (they are notified), e.g. "
                  "ask a stale document's owner to re-verify it. To ask the requester now, use ask_user.")
def add_open_question(ctx: ToolContext, inp: AddQuestionIn) -> ToolResult:
    target: User | None = None
    if inp.ask_to_user_id:
        target = ctx.db.get(User, inp.ask_to_user_id)
        if target is None:
            raise ToolError("ask_to_user_id not found")
    elif inp.ask_to_role:
        people = users_with_role(ctx.db, inp.ask_to_role)
        target = people[0] if people else None
    q = OpenQuestion(case_id=ctx.case_id, question=inp.question, why=inp.why, blocking=inp.blocking,
                     status=QuestionStatus.open.value, asked_to_user_id=target.id if target else None)
    ctx.db.add(q)
    ctx.db.flush()
    if target is not None:
        case = ctx.case
        notify_users(ctx.db, [target.id], title=f"Question on CASE-{case.number}", body=f"{inp.question}\n\nWhy: {inp.why}",
                     case_id=ctx.case_id, email=True)
    _understanding_changed(ctx, "question")
    return ToolResult(content={"question_id": str(q.id), "routed_to": target.name if target else None})


class ResolveQuestionIn(BaseModel):
    id: UUID
    answer_fact_id: UUID | None = Field(description="Fact that answers it (record_fact first).")
    dropped_reason: str | None = Field(description="Why the question no longer matters (if not answered).")


@tool(name="resolve_question", tier=ToolTier.case_write, input_model=ResolveQuestionIn,
      description="Mark an open question answered (link the answering fact) or dropped (give the reason).")
def resolve_question(ctx: ToolContext, inp: ResolveQuestionIn) -> ToolResult:
    q = ctx.db.get(OpenQuestion, inp.id)
    if q is None or q.case_id != ctx.case_id:
        raise ToolError("question not found on this case")
    if inp.answer_fact_id is None and not inp.dropped_reason:
        raise ToolError("give answer_fact_id or dropped_reason")
    if inp.answer_fact_id is not None:
        f = ctx.db.get(Fact, inp.answer_fact_id)
        if f is None or f.case_id != ctx.case_id:
            raise ToolError("answer_fact_id not found on this case")
        q.status, q.answer_fact_id = QuestionStatus.answered.value, f.id
    else:
        q.status = QuestionStatus.dropped.value
        q.why = f"{q.why or ''} [dropped: {inp.dropped_reason}]".strip()
    q.resolved_at = datetime.now(UTC)
    ctx.db.flush()
    _understanding_changed(ctx, "question")
    return ToolResult(content={"question_id": str(q.id), "status": q.status})


class Question(BaseModel):
    text: str = Field(description="The question, in plain language, specific (ask for an example or number "
                                  "rather than 'more details').")
    why: str = Field(description="One short reason shown to the user.")
    fact_key: str | None = Field(description="The fact key this question would fill (used by the redundancy "
                                             "guard), e.g. example_date.")
    blocking: bool = Field(description="True if you cannot make progress without the answer.")


class AskUserIn(BaseModel):
    questions: list[Question] = Field(min_length=1, max_length=3, description="1–3 questions, most impactful "
                                                                              "first.")
    preface: str | None = Field(description="Optional one or two sentences before the questions (e.g. restate "
                                            "intent, share what you already found).")
    to_user_id: UUID | None = Field(description="Ask someone other than the requester.")


def _redundancy_problem(ctx: ToolContext, questions: list[Question]) -> str | None:
    facts = ctx.db.execute(select(Fact).where(Fact.case_id == ctx.case_id, Fact.superseded_by_id.is_(None))
                           ).scalars().all()
    by_key = {f.key: f for f in facts}
    for q in questions:
        if q.fact_key and q.fact_key.strip().lower() in by_key:
            f = by_key[q.fact_key.strip().lower()]
            return (f"Question “{q.text}” is already answered by fact {f.key} = “{f.value}” (fact_id {f.id}, "
                    f"source {f.source}). Use it, or challenge it explicitly if you doubt it.")
    asked = ctx.db.execute(select(OpenQuestion).where(
        OpenQuestion.case_id == ctx.case_id,
        (OpenQuestion.asked_to_user_id.is_not(None)) | (OpenQuestion.status == QuestionStatus.answered.value),
    )).scalars().all()
    texts = [q.text for q in questions]
    fact_texts = [f"{f.key.replace('_', ' ')}: {f.value}" for f in facts]
    asked_texts = [a.question for a in asked]
    if not (fact_texts or asked_texts):
        return None
    vecs = embed(texts + fact_texts + asked_texts)
    qv, fv, av = vecs[: len(texts)], vecs[len(texts): len(texts) + len(fact_texts)], vecs[len(texts) + len(fact_texts):]
    for i, q in enumerate(questions):
        for j, f in enumerate(facts):
            if _cos(qv[i], fv[j]) > REDUNDANCY_THRESHOLD:
                return (f"Question “{q.text}” looks answered by fact {f.key} = “{f.value}” (fact_id {f.id}). "
                        "Do not ask again; use the fact or challenge it with evidence.")
        for j, a in enumerate(asked):
            if _cos(qv[i], av[j]) > REDUNDANCY_THRESHOLD:
                state = "answered" if a.status == QuestionStatus.answered.value else "already asked and pending"
                return (f"Question “{q.text}” duplicates an earlier question ({state}): “{a.question}” "
                        f"(question_id {a.id}).")
    return None


@tool(name="ask_user", tier=ToolTier.case_write, input_model=AskUserIn,
      description="Ask the requester (or another user) 1–3 targeted questions in one message, each with a why. "
                  "Refused if the case already answers a question (redundancy guard). Moves the case to "
                  "waiting_on_requester only when a question is blocking. Ends your turn.")
def ask_user(ctx: ToolContext, inp: AskUserIn) -> ToolResult:
    problem = _redundancy_problem(ctx, inp.questions)
    if problem:
        raise ToolError(problem)
    case = ctx.case
    target_id = inp.to_user_id or case.requester_id
    if ctx.db.get(User, target_id) is None:
        raise ToolError("to_user_id not found")
    lines = [inp.preface.strip()] if inp.preface else []
    multiple = len(inp.questions) > 1
    for i, q in enumerate(inp.questions, 1):
        prefix = f"{i}. " if multiple else ""
        lines.append(f"{prefix}{q.text.strip()}\n   _Why I'm asking: {q.why.strip()}_")
    rows = []
    for q in inp.questions:
        row = OpenQuestion(case_id=ctx.case_id, question=q.text, why=q.why, blocking=q.blocking,
                           status=QuestionStatus.open.value, asked_to_user_id=target_id)
        ctx.db.add(row)
        rows.append(row)
    ctx.db.flush()
    msg = post_message(ctx.db, case, "\n\n".join(lines),
                       meta={"kind": "questions", "question_ids": [str(r.id) for r in rows],
                             "to_user_id": str(target_id)})
    if target_id != case.requester_id:
        notify_users(ctx.db, [target_id], title=f"Question on CASE-{case.number}", body="\n\n".join(lines),
                     case_id=ctx.case_id, email=True)
    moved = None
    if any(q.blocking for q in inp.questions) and case_state.can_transition(case.status,
                                                                            CaseStatus.waiting_on_requester):
        case_state.transition(ctx.db, case, CaseStatus.waiting_on_requester, actor_type=AuthorType.agent.value,
                              reason="blocking question asked")
        ctx.turn.note("status_changed")
        moved = CaseStatus.waiting_on_requester.value
    _understanding_changed(ctx, "question")
    return ToolResult(content={"message_id": str(msg.id), "question_ids": [str(r.id) for r in rows],
                               "status": moved or case.status}, end_turn=True)


# ---------------------------------------------------------------- sufficiency, messages, status
class SufficiencyIn(BaseModel):
    score: float = Field(ge=0, le=1, description="How sufficient the understanding is for the next action.")
    remaining_gaps: list[str] = Field(description="Gaps still open (may be empty).")
    rationale: str = Field(description="Why this is (not) enough to proceed; what you'll do about the gaps.")


@tool(name="set_sufficiency", tier=ToolTier.case_write, input_model=SufficiencyIn,
      description="Declare explicitly how complete the understanding is and whether you can move on (A-7).")
def set_sufficiency(ctx: ToolContext, inp: SufficiencyIn) -> ToolResult:
    case = ctx.case
    case.sufficiency_score = inp.score
    ctx.db.flush()
    ctx.audit("understanding.sufficiency", {"score": inp.score, "remaining_gaps": inp.remaining_gaps,
                                            "rationale": inp.rationale})
    ctx.emit("understanding.updated", {"what": "sufficiency", "score": inp.score, "remaining_gaps": inp.remaining_gaps})
    return ToolResult(content={"sufficiency_score": inp.score, "remaining_gaps": inp.remaining_gaps})


class PostMessageIn(BaseModel):
    text: str = Field(description="A short, plain-language progress update for the requester (not a question).")


@tool(name="post_message", tier=ToolTier.notify, input_model=PostMessageIn,
      description="Post a progress update to the case conversation. Use ask_user for questions.")
def post_message_tool(ctx: ToolContext, inp: PostMessageIn) -> ToolResult:
    msg = post_message(ctx.db, ctx.case, inp.text.strip(), meta={"kind": "progress"})
    return ToolResult(content={"message_id": str(msg.id)})


class SetStatusIn(BaseModel):
    to: CaseStatus
    reason: str = Field(description="Why the case moves now (shown in the audit trail).")


@tool(name="set_case_status", tier=ToolTier.case_write, input_model=SetStatusIn,
      description="Move the case to a new status. Illegal transitions are refused with the allowed targets.")
def set_case_status(ctx: ToolContext, inp: SetStatusIn) -> ToolResult:
    case = ctx.case
    frm = case.status
    if frm == inp.to.value:
        return ToolResult(content={"status": frm, "note": "already in this status"})
    try:
        case_state.transition(ctx.db, case, inp.to, actor_type=AuthorType.agent.value, reason=inp.reason)
    except case_state.IllegalTransition as exc:
        allowed = sorted(s.value for s in case_state.ALLOWED.get(CaseStatus(frm), set()))
        raise ToolError(f"{exc}. From {frm} the allowed targets are: {', '.join(allowed)}.") from exc
    ctx.turn.note("status_changed")
    return ToolResult(content={"from": frm, "to": case.status})
