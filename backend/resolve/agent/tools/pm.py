"""Product-management tools (D-0…D-12, S-2, S-4): discovery, a versioned structured PRD, decisions with an
approval-gated lifecycle, conflict handling, PRD approval and ticket generation from the approved version.

Agreed decisions are never edited here: `update_prd_sections` refuses changes to locked content and points
the agent at `raise_conflict` / `propose_decision_change`.
"""

from __future__ import annotations

import json
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from resolve.agent.common import notify_users, post_message, upsert_fact, users_with_role
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.agent.tools.observability import SqlIn, run_sql_readonly
from resolve.core import case_state
from resolve.core.enums import (
    ApprovalSubject,
    AuthorType,
    CaseStatus,
    ConflictStatus,
    DecisionStatus,
    FactSource,
    PrdStatus,
    QuestionStatus,
    Role,
    ToolTier,
)
from resolve.core.models import Conflict, Decision, Message, OpenQuestion, Prd, User
from resolve.pm import conflicts, decisions, ticket_gen
from resolve.pm import prd as prdmod

PRD_TIMEOUT_S = 240


# ---------------------------------------------------------------- helpers
def _prd(ctx: ToolContext, required: bool = True) -> Prd | None:
    p = prdmod.prd_for_case(ctx.db, ctx.case_id)
    if p is None and required:
        raise ToolError("this case has no PRD yet; call start_prd first")
    return p


def _patch(ctx: ToolContext, patch: dict, reason: str) -> dict:
    p = _prd(ctx)
    try:
        v = prdmod.new_version(ctx.db, p.id, patch, reason, None, author_type=AuthorType.agent.value)
    except prdmod.AgreedDecisionViolation as exc:
        raise ToolError(f"{exc} Use check_statement_against_decisions / raise_conflict when new information "
                        "contradicts the decision, or propose_decision_change to change it through approval.") from exc
    except prdmod.PrdError as exc:
        raise ToolError(str(exc)) from exc
    ctx.turn.note("new_information")
    return {"prd_id": str(p.id), "version": v.version, "status": p.status}


def _move(ctx: ToolContext, to: CaseStatus, reason: str) -> str:
    case = ctx.case
    if case.status != to.value and case_state.can_transition(case.status, to):
        try:
            case_state.transition(ctx.db, case, to, actor_type=AuthorType.agent.value, reason=reason)
            ctx.turn.note("status_changed")
        except case_state.IllegalTransition:
            pass
    return case.status


def _author(ctx: ToolContext, user_id: UUID | None, role: Role | None) -> User | None:
    if user_id:
        u = ctx.db.get(User, user_id)
        if u is None:
            raise ToolError("author_user_id not found (see 'People on this case' in the context)")
        return u
    if role:
        people = users_with_role(ctx.db, role)
        if people:
            return people[0]
    last = ctx.db.execute(select(Message.author_id).where(Message.case_id == ctx.case_id,
                                                          Message.author_type == AuthorType.user.value,
                                                          Message.author_id.is_not(None))
                          .order_by(Message.created_at.desc()).limit(1)).scalar()
    return ctx.db.get(User, last) if last else None


def _roles_for(ctx: ToolContext, roles: list[Role], user_ids: list[UUID]) -> tuple[list[Role], list[str]]:
    out: list[Role] = [Role(r) for r in roles]
    names = []
    for uid in user_ids:
        u = ctx.db.get(User, uid)
        if u is None:
            raise ToolError(f"approver {uid} not found")
        out.append(Role(u.role))
        names.append(f"{u.name} ({u.role})")
    out = [r for r in dict.fromkeys(out) if r != Role.requester]
    return out, names


# ---------------------------------------------------------------- PRD lifecycle
class StartPrdIn(BaseModel):
    title: str = Field(description="Short PRD title, e.g. 'After-call work reduction for calling agents'.")


@tool(name="start_prd", tier=ToolTier.case_write, input_model=StartPrdIn,
      description="Create the case's PRD (version 1, empty structured schema) and move the case to prd_drafting. "
                  "Returns the existing PRD if one exists.")
def start_prd(ctx: ToolContext, inp: StartPrdIn) -> ToolResult:
    p = prdmod.create_prd(ctx.db, ctx.case_id, inp.title.strip(), author_type=AuthorType.agent.value)
    status = _move(ctx, CaseStatus.prd_drafting, f"PRD started: {p.title}")
    return ToolResult(content={"prd_id": str(p.id), "version": p.current_version, "status": p.status,
                               "case_status": status, "sections": prdmod.SECTIONS})


class GetPrdIn(BaseModel):
    version: int | None = Field(description="Version to read; null = current.")
    include_markdown: bool = Field(description="Include the rendered markdown (long).")


@tool(name="get_prd", tier=ToolTier.read, input_model=GetPrdIn,
      description="Read the PRD content (structured sections), decisions, locked sections and open conflicts.")
def get_prd(ctx: ToolContext, inp: GetPrdIn) -> ToolResult:
    p = _prd(ctx)
    v = prdmod.get_version(ctx.db, p.id, inp.version or p.current_version)
    if v is None:
        raise ToolError(f"version {inp.version} not found")
    open_conflicts = ctx.db.execute(select(Conflict).where(Conflict.prd_id == p.id,
                                                           Conflict.status == ConflictStatus.open.value)).scalars()
    out = {"prd_id": str(p.id), "title": p.title, "version": v.version, "current_version": p.current_version,
           "approved_version": p.approved_version, "status": p.status, "content": v.content,
           "decisions": prdmod.decision_rows(ctx.db, p.id), "locked": prdmod.locked_sections(ctx.db, p.id),
           "open_conflicts": [conflicts.conflict_dict(ctx.db, c) for c in open_conflicts]}
    if inp.include_markdown:
        out["markdown"] = v.markdown
    return ToolResult(content=out)


class UpdateSectionsIn(BaseModel):
    patch_json: str = Field(description=(
        "JSON object of PRD section updates (CONTRACTS §9.2 keys). Dict sections merge; list items with an id "
        "(FR-n, US-n, AC-n, NFR-n) or name/option/q/text merge by that key, new items are appended (ids are "
        "assigned); {\"id\":\"FR-2\",\"_delete\":true} removes an item; {\"_replace\": value} replaces a value. "
        "Example: {\"functional_requirements\":[{\"text\":\"Export as CSV\",\"decision_codes\":[]}],"
        "\"acceptance_criteria\":[{\"given\":\"…\",\"when\":\"…\",\"then\":\"…\",\"story_id\":\"US-1\"}]}"))
    change_reason: str = Field(description="Why this version exists (shown in the version history).")


@tool(name="update_prd_sections", tier=ToolTier.case_write, input_model=UpdateSectionsIn,
      description="Write PRD section updates as a new immutable version. Content locked by agreed decisions is "
                  "refused: raise a conflict or propose a decision change instead.")
def update_prd_sections(ctx: ToolContext, inp: UpdateSectionsIn) -> ToolResult:
    try:
        patch = json.loads(inp.patch_json)
    except ValueError as exc:
        raise ToolError(f"patch_json is not valid JSON: {exc}") from exc
    if not isinstance(patch, dict):
        raise ToolError("patch_json must be a JSON object")
    return ToolResult(content=_patch(ctx, patch, inp.change_reason))


class Persona(BaseModel):
    name: str
    count: int | None = Field(description="How many people, if known from data or the requester (else null).")
    pain: str


class BaselineMetric(BaseModel):
    name: str
    value: str | None = Field(description="Measured value with unit; null if unknown (never invent numbers).")
    source: str = Field(description="'verified: <tool/evidence id>' or 'assumption: <owner to confirm>'.")


class DiscoveryIn(BaseModel):
    problem: str | None = Field(description="The business problem in the requester's terms (not the solution).")
    personas: list[Persona] | None
    baseline_metrics: list[BaselineMetric] | None
    current_state: str | None = Field(description="Current workflow and pain points.")


@tool(name="record_discovery", tier=ToolTier.case_write, input_model=DiscoveryIn,
      description="Record discovery findings in both the PRD (problem, personas, current state, baseline metrics) "
                  "and the case facts. Pass null for parts you have not learned yet.")
def record_discovery(ctx: ToolContext, inp: DiscoveryIn) -> ToolResult:
    patch: dict = {}
    if inp.problem:
        patch["problem"] = inp.problem.strip()
        upsert_fact(ctx.db, ctx.case_id, key="discovery.problem", value=inp.problem.strip(),
                    source=FactSource.agent_inference.value, confidence=0.8)
    if inp.personas:
        patch["personas"] = [p.model_dump() for p in inp.personas]
        upsert_fact(ctx.db, ctx.case_id, key="discovery.personas",
                    value="; ".join(f"{p.name} ({p.count if p.count is not None else '?'}): {p.pain}"
                                    for p in inp.personas), source=FactSource.agent_inference.value, confidence=0.7)
    cs: dict = {}
    if inp.current_state:
        cs["description"] = inp.current_state.strip()
        upsert_fact(ctx.db, ctx.case_id, key="discovery.current_state", value=inp.current_state.strip(),
                    source=FactSource.agent_inference.value, confidence=0.7)
    if inp.baseline_metrics:
        cs["baseline_metrics"] = [m.model_dump() for m in inp.baseline_metrics]
        for m in inp.baseline_metrics:
            verified = m.source.lower().startswith("verified")
            upsert_fact(ctx.db, ctx.case_id, key=f"baseline.{m.name.strip().lower().replace(' ', '_')[:60]}",
                        value=f"{m.value if m.value is not None else 'unknown'} ({m.source})",
                        source=FactSource.tool.value if verified else FactSource.agent_inference.value,
                        confidence=0.95 if verified else 0.4)
    if cs:
        patch["current_state"] = cs
    if not patch:
        raise ToolError("nothing to record")
    return ToolResult(content=_patch(ctx, patch, "discovery findings"))


class DiscoverySqlIn(BaseModel):
    sql: str = Field(description="One SELECT/WITH on the CollectPro DB, e.g. per-agent talk/acw/idle shares from "
                                 "agent_activity, connects per hour, team sizes.")


@tool(name="query_metrics_for_discovery", tier=ToolTier.read, input_model=DiscoverySqlIn,
      description="Pull baseline numbers for discovery from CollectPro data (read-only, masked PII), e.g. "
                  "agent_activity: share of time in talk vs after-call work (acw) vs idle, connects per hour. Results "
                  "are stored as evidence you can cite as 'verified (evidence id)'.")
def query_metrics_for_discovery(ctx: ToolContext, inp: DiscoverySqlIn) -> ToolResult:
    return run_sql_readonly(ctx, SqlIn(sql=inp.sql, unmasked=False))


class AlternativeIn(BaseModel):
    option: str
    pros: list[str]
    cons: list[str]
    why_not: str | None = Field(description="Why it is not the chosen option (null for the chosen one).")


@tool(name="add_alternative", tier=ToolTier.case_write, input_model=AlternativeIn,
      description="Add (or update by option name) an alternative with trade-offs to the PRD.")
def add_alternative(ctx: ToolContext, inp: AlternativeIn) -> ToolResult:
    return ToolResult(content=_patch(ctx, {"alternatives": [{"option": inp.option, "pros": inp.pros,
                                                             "cons": inp.cons, "why_not": inp.why_not or ""}]},
                                     f"alternative: {inp.option[:80]}"))


class EdgeCaseIn(BaseModel):
    text: str


@tool(name="add_edge_case", tier=ToolTier.case_write, input_model=EdgeCaseIn,
      description="Add an edge case to the PRD (e.g. mixed-language speech, consent to record, PII in summaries).")
def add_edge_case(ctx: ToolContext, inp: EdgeCaseIn) -> ToolResult:
    return ToolResult(content=_patch(ctx, {"edge_cases": [inp.text.strip()]}, "edge case added"))


class PrdQuestionIn(BaseModel):
    q: str
    why: str = Field(description="Why the answer matters for the PRD.")
    owner_user_id: UUID | None
    owner_role: Role | None = Field(description="Route to someone in this role when no user is known.")
    blocking: bool


@tool(name="add_prd_open_question", tier=ToolTier.case_write, input_model=PrdQuestionIn,
      description="Add an open question to the PRD and route it to its owner (user or role): also creates an open "
                  "question on the case and notifies the owner (follow-ups chase it).")
def add_prd_open_question(ctx: ToolContext, inp: PrdQuestionIn) -> ToolResult:
    owner = _author(ctx, inp.owner_user_id, inp.owner_role) if (inp.owner_user_id or inp.owner_role) else None
    case = ctx.case
    owner = owner or ctx.db.get(User, case.requester_id)
    res = _patch(ctx, {"open_questions": [{"q": inp.q.strip(), "owner_user_id": str(owner.id),
                                           "owner_name": owner.name, "owner_role": owner.role, "status": "open"}]},
                 "open question added")
    oq = OpenQuestion(case_id=ctx.case_id, question=inp.q.strip(), why=inp.why, blocking=inp.blocking,
                      asked_to_user_id=owner.id, status=QuestionStatus.open.value)
    ctx.db.add(oq)
    ctx.db.flush()
    notify_users(ctx.db, [owner.id], title=f"PRD question on CASE-{case.number}",
                 body=f"{inp.q}\n\nWhy it matters: {inp.why}\nPlease answer on the case.", case_id=ctx.case_id,
                 email=True)
    from resolve.ownership.followups import schedule

    schedule(ctx.db, case_id=ctx.case_id, target_user_id=owner.id, kind="info_request",
             reason=f"PRD open question: {inp.q.strip()[:300]}", question_id=oq.id)
    return ToolResult(content={**res, "question_id": str(oq.id), "routed_to": f"{owner.name} ({owner.role})"})


# ---------------------------------------------------------------- decisions
class ProposeDecisionIn(BaseModel):
    section: str | None = Field(description="Section the decision covers: a section key ('proposed_solution') or "
                                            "one item ('functional_requirements/FR-3'); null if general.")
    statement: str
    proposed_by_user_id: UUID | None = Field(description="Who proposed it (null = the agent).")


@tool(name="propose_decision", tier=ToolTier.case_write, input_model=ProposeDecisionIn,
      description="Record a proposed decision (D-n). It becomes agreed only through mark_decision_agreed approval. "
                  "Reference its code in functional_requirements[].decision_codes.")
def propose_decision(ctx: ToolContext, inp: ProposeDecisionIn) -> ToolResult:
    p = _prd(ctx)
    d = decisions.propose(ctx.db, p.id, inp.section, inp.statement, inp.proposed_by_user_id,
                          actor_type=AuthorType.agent.value)
    prdmod.rerender_current(ctx.db, p, f"Decision {d.code} proposed", author_type=AuthorType.agent.value)
    return ToolResult(content={"decision_id": str(d.id), "code": d.code, "status": d.status})


class MarkAgreedIn(BaseModel):
    decision_code: str = Field(description="e.g. D-3")
    approvers: list[Role] = Field(description="Roles who must agree besides the product manager (e.g. ops_manager "
                                              "for an ops decision, compliance_officer for PII/compliance).")
    approver_user_ids: list[UUID] = Field(description="Specific people who must agree (their role is used).")
    requester_update: str | None = Field(description="Optional note to the requester.")


@tool(name="mark_decision_agreed", tier=ToolTier.approval_required, input_model=MarkAgreedIn, handles_approval=True,
      approval_subject=ApprovalSubject.decision,
      description="Ask for a decision to become agreed. Creates an approval (product manager + the approvers you "
                  "name); the decision is agreed only when every approver approves. Ends your turn.")
def mark_decision_agreed(ctx: ToolContext, inp: MarkAgreedIn) -> ToolResult:
    p = _prd(ctx)
    try:
        d = decisions.resolve_ref(ctx.db, p.id, inp.decision_code)
    except decisions.DecisionError as exc:
        raise ToolError(str(exc)) from exc
    if d.status != DecisionStatus.proposed.value:
        raise ToolError(f"{d.code} is {d.status}; only proposed decisions can be agreed")
    roles, names = _roles_for(ctx, list(ctx.approval_roles or [Role.product_manager]) + list(inp.approvers),
                              inp.approver_user_ids)
    case = ctx.case
    payload = {"prd_id": str(p.id), "decision_id": str(d.id), "code": d.code, "statement": d.statement,
               "section": d.section, "approver_names": names,
               "summary": f"CASE-{case.number}: agree decision {d.code} — {d.statement[:250]}"}
    gid = ctx.request_approval(ApprovalSubject.decision, payload, roles=roles, subject_id=d.id)
    if inp.requester_update:
        post_message(ctx.db, case, inp.requester_update.strip(),
                     meta={"kind": "approval_requested", "approval_group_id": str(gid)})
    return ToolResult(content={"status": "approval_requested", "group_id": str(gid), "decision": d.code,
                               "approver_roles": [r.value for r in roles]}, end_turn=True)


# ---------------------------------------------------------------- conflicts
class CheckStatementIn(BaseModel):
    statement: str = Field(description="The new statement / requirement, quoted as said.")
    author_user_id: UUID | None = Field(description="Who said it (see 'People on this case'); null = latest "
                                                    "message author.")
    author_role: Role | None


@tool(name="check_statement_against_decisions", tier=ToolTier.case_write, input_model=CheckStatementIn,
      timeout_s=PRD_TIMEOUT_S,
      description="Check a new statement against the PRD's agreed/proposed decisions (LLM judge with business rules "
                  "and docs). If it contradicts a decision, a conflict is raised automatically (decision contested, "
                  "dependent tickets blocked, parties notified) — the PRD is NOT edited. Run this before writing new "
                  "information that touches decided content.")
def check_statement_against_decisions(ctx: ToolContext, inp: CheckStatementIn) -> ToolResult:
    p = _prd(ctx)
    author = _author(ctx, inp.author_user_id, inp.author_role)
    try:
        results = conflicts.detect(ctx.db, p.id, inp.statement, author.id if author else None, job_id=ctx.job_id)
    except conflicts.ConflictError as exc:
        raise ToolError(str(exc)) from exc
    raised = []
    for r in results:
        if not r["contradiction"]:
            continue
        c = conflicts.raise_conflict(ctx.db, prd_id=p.id, decision_id=UUID(r["decision_id"]),
                                     statement=inp.statement, raised_by_user_id=author.id if author else None,
                                     explanation=r["explanation"], knowledge=r.get("knowledge"))
        raised.append({"conflict_id": str(c.id), "label": conflicts.conflict_label(ctx.db, c), "decision": r["code"],
                       "explanation": r["explanation"]})
    if raised:
        ctx.turn.note("new_information")
    return ToolResult(content={"checked": [{k: v for k, v in r.items() if k != "knowledge"} for r in results],
                               "conflicts_raised": raised,
                               "next": ("Do not edit the PRD for this statement. Explain the conflict to the parties, "
                                        "call propose_conflict_options, then propose_decision_change.")
                               if raised else "No contradiction: you may record the statement in the PRD."})


class RaiseConflictIn(BaseModel):
    decision_code: str
    statement: str
    author_user_id: UUID | None
    explanation: str = Field(description="Why the statement contradicts the decision; cite rules/docs.")


@tool(name="raise_conflict", tier=ToolTier.case_write, input_model=RaiseConflictIn,
      description="Raise a conflict on a decision directly (when you already know it is contradicted). Marks the "
                  "decision contested, blocks dependent tickets, notifies the parties. Never edits the PRD.")
def raise_conflict_tool(ctx: ToolContext, inp: RaiseConflictIn) -> ToolResult:
    p = _prd(ctx)
    try:
        d = decisions.resolve_ref(ctx.db, p.id, inp.decision_code)
        author = _author(ctx, inp.author_user_id, None)
        c = conflicts.raise_conflict(ctx.db, prd_id=p.id, decision_id=d.id, statement=inp.statement,
                                     raised_by_user_id=author.id if author else None, explanation=inp.explanation)
    except (decisions.DecisionError, conflicts.ConflictError) as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult(content=conflicts.conflict_dict(ctx.db, c))


class ConflictOptionsIn(BaseModel):
    conflict_id: UUID


@tool(name="propose_conflict_options", tier=ToolTier.case_write, input_model=ConflictOptionsIn,
      timeout_s=PRD_TIMEOUT_S,
      description="Draft 2-4 resolution options with trade-offs for an open conflict (stored on the conflict).")
def propose_conflict_options(ctx: ToolContext, inp: ConflictOptionsIn) -> ToolResult:
    try:
        options = conflicts.propose_options(ctx.db, inp.conflict_id, job_id=ctx.job_id)
    except conflicts.ConflictError as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult(content={"conflict_id": str(inp.conflict_id), "options": options})


class DecisionChangeIn(BaseModel):
    conflict_id: UUID | None = Field(description="The open conflict being resolved (null for a change without one).")
    decision_code: str | None = Field(description="Decision to change when there is no conflict.")
    option_key: str | None = Field(description="Option key from propose_conflict_options ('keep' re-affirms).")
    new_statement: str | None = Field(description="New decision text (required when replacing without an option "
                                                  "that carries one).")
    rationale: str
    approver_roles: list[Role] = Field(description="Extra approver roles (product_manager and the conflict "
                                                   "parties' roles are always included).")
    approver_user_ids: list[UUID]


@tool(name="propose_decision_change", tier=ToolTier.case_write, input_model=DecisionChangeIn,
      description="Request approval for resolving a conflict (chosen option) or superseding an agreed decision. "
                  "On approval the decision is superseded (or re-affirmed), a new PRD version is written and blocked "
                  "tickets are unblocked. Ends your turn.")
def propose_decision_change(ctx: ToolContext, inp: DecisionChangeIn) -> ToolResult:
    p = _prd(ctx)
    case = ctx.case
    extra_roles: list[Role] = [Role.product_manager, *inp.approver_roles]
    payload: dict = {"prd_id": str(p.id), "rationale": inp.rationale, "new_statement": inp.new_statement}
    if inp.conflict_id:
        c = ctx.db.get(Conflict, inp.conflict_id)
        if c is None or c.prd_id != p.id or c.status != ConflictStatus.open.value:
            raise ToolError("open conflict not found on this PRD")
        opt = conflicts.option_by_key(c, inp.option_key or "") if inp.option_key else None
        keep = (inp.option_key or "").lower() in ("keep", "reaffirm") or bool(opt and opt.get("keeps_decision"))
        if not keep and not (inp.new_statement or (opt or {}).get("new_decision_statement")):
            raise ToolError("replacing the decision needs new_statement or an option with new_decision_statement")
        d = ctx.db.get(Decision, c.decision_id)
        for uid in c.parties or []:
            u = ctx.db.get(User, uid)
            if u is not None:
                extra_roles.append(Role(u.role))
        label = conflicts.conflict_label(ctx.db, c)
        payload.update({"conflict_id": str(c.id), "option": inp.option_key or ("keep" if keep else "custom"),
                        "option_detail": opt, "decision_id": str(d.id), "code": d.code,
                        "summary": (f"CASE-{case.number}: resolve conflict {label} on {d.code} — "
                                    f"{'keep ' + d.code if keep else 'replace with: ' + (inp.new_statement or opt.get('new_decision_statement'))[:200]}")})
        subject_id = c.id
    else:
        if not inp.decision_code or not inp.new_statement:
            raise ToolError("without a conflict, give decision_code and new_statement")
        try:
            d = decisions.resolve_ref(ctx.db, p.id, inp.decision_code)
        except decisions.DecisionError as exc:
            raise ToolError(str(exc)) from exc
        if d.status not in (DecisionStatus.agreed.value, DecisionStatus.contested.value):
            raise ToolError(f"{d.code} is {d.status}; proposed decisions can simply be re-proposed")
        payload.update({"decision_id": str(d.id), "code": d.code,
                        "summary": f"CASE-{case.number}: supersede {d.code} with: {inp.new_statement[:200]}"})
        subject_id = d.id
    roles, names = _roles_for(ctx, extra_roles, inp.approver_user_ids)
    payload["approver_names"] = names
    gid = ctx.request_approval(ApprovalSubject.conflict_resolution, payload, roles=roles, subject_id=subject_id)
    return ToolResult(content={"status": "approval_requested", "group_id": str(gid),
                               "approver_roles": [r.value for r in roles]}, end_turn=True)


# ---------------------------------------------------------------- approval and tickets
class PrdApprovalIn(BaseModel):
    approver_roles: list[Role] = Field(description="Roles who approve the PRD (product_manager is always "
                                                   "included; add ops_manager / compliance_officer / eng_lead as "
                                                   "the content requires).")
    approver_user_ids: list[UUID]
    requester_update: str = Field(description="Plain-language note to the requester.")


@tool(name="request_prd_approval", tier=ToolTier.case_write, input_model=PrdApprovalIn,
      description="Request approval of the current PRD version (approvers see the diff from the last approved "
                  "version). Moves the case to prd_review. Ends your turn.")
def request_prd_approval(ctx: ToolContext, inp: PrdApprovalIn) -> ToolResult:
    p = _prd(ctx)
    content = prdmod.current_content(ctx.db, p)
    missing = [s for s in ("problem", "user_stories", "functional_requirements", "acceptance_criteria",
                           "success_metrics") if not content.get(s)]
    if missing:
        raise ToolError(f"the PRD is not ready for approval: empty {', '.join(missing)}")
    bad_metrics = [m.get("name") for m in content["success_metrics"]
                   if not all(m.get(k) not in (None, "") for k in ("target", "method", "timeframe"))]
    if bad_metrics:
        raise ToolError(f"success metrics need baseline (or 'unknown — to measure'), target, method and timeframe: "
                        f"{bad_metrics}")
    open_c = ctx.db.execute(select(Conflict.id).where(Conflict.prd_id == p.id,
                                                      Conflict.status == ConflictStatus.open.value)).first()
    if open_c:
        raise ToolError("resolve the open conflict(s) before requesting PRD approval")
    base_v = p.approved_version or 1
    d = prdmod.diff(ctx.db, p.id, base_v, p.current_version) if base_v != p.current_version else None
    roles, names = _roles_for(ctx, [Role.product_manager, *inp.approver_roles], inp.approver_user_ids)
    case = ctx.case
    payload = {"prd_id": str(p.id), "version": p.current_version, "title": p.title,
               "diff_from_version": base_v if p.approved_version else None,
               "changed_sections": d["changed_sections"] if d else prdmod.SECTIONS,
               "markdown_diff": (d["markdown_diff"][:20000] if d else None), "approver_names": names,
               "summary": f"CASE-{case.number}: approve PRD “{p.title}” v{p.current_version}"
                          + (f" (changes since v{base_v}: {', '.join(d['changed_sections'])})" if d and p.approved_version
                             else "")}
    gid = ctx.request_approval(ApprovalSubject.prd_version, payload, roles=roles, subject_id=p.id, due_in_hours=48)
    p.status = PrdStatus.in_review.value
    ctx.db.flush()
    status = _move(ctx, CaseStatus.prd_review, f"PRD v{p.current_version} sent for approval")
    post_message(ctx.db, case, inp.requester_update.strip(),
                 meta={"kind": "approval_requested", "approval_group_id": str(gid)})
    return ToolResult(content={"status": "approval_requested", "group_id": str(gid), "version": p.current_version,
                               "approver_roles": [r.value for r in roles], "case_status": status}, end_turn=True)


class GenerateTicketsIn(BaseModel):
    requester_update: str | None = Field(description="Optional plain-language note to the requester.")


@tool(name="generate_tickets", tier=ToolTier.ticket_write, input_model=GenerateTicketsIn, timeout_s=PRD_TIMEOUT_S,
      description="Generate delivery tickets (epic → stories → tasks with acceptance criteria, PRD section refs, "
                  "dependencies, suggested assignees) from the APPROVED PRD version, and move the case to "
                  "in_delivery.")
def generate_tickets(ctx: ToolContext, inp: GenerateTicketsIn) -> ToolResult:
    p = _prd(ctx)
    if p.approved_version is None:
        raise ToolError("the PRD has no approved version; call request_prd_approval first")
    try:
        result = ticket_gen.generate(ctx.db, p, job_id=ctx.job_id)
    except ticket_gen.TicketGenError as exc:
        raise ToolError(str(exc)) from exc
    status = _move(ctx, CaseStatus.in_delivery, f"{len(result['tickets'])} tickets generated from PRD "
                                                f"v{result['prd_version']}")
    if inp.requester_update:
        post_message(ctx.db, ctx.case, inp.requester_update.strip(), meta={"kind": "progress"})
    return ToolResult(content={**result, "case_status": status})
