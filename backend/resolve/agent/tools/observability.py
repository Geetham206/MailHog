"""Investigation tools over the staging/sandbox CollectPro (C-1…C-5): logs, API (GET, staging only),
read-only SQL, config reads, hypotheses and evidence, problem framing. Every investigation result is
stored as an evidence row and its id is returned so the agent can cite it."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from resolve.agent.common import add_evidence, upsert_fact
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.core.enums import Env, EvidenceKind, FactSource, HypothesisStatus, ToolTier
from resolve.core.models import Hypothesis

MAX_PAYLOAD_CHARS = 20000


def _clip_payload(obj) -> dict:
    raw = json.dumps(obj, default=str)
    if len(raw) <= MAX_PAYLOAD_CHARS:
        return json.loads(raw)
    return {"truncated": True, "preview": raw[:MAX_PAYLOAD_CHARS]}


def _evidence(ctx: ToolContext, kind: EvidenceKind, summary: str, payload, hypothesis_id: UUID | None = None):
    ev = add_evidence(ctx.db, ctx.case_id, kind=kind, summary=summary, payload=_clip_payload(payload),
                      hypothesis_id=hypothesis_id, tool_call_id=ctx.tool_call_id)
    ctx.turn.note("new_information")
    return ev


# ---------------------------------------------------------------- logs
class SearchLogsIn(BaseModel):
    query: str = Field(description="Space-separated terms (AND): key=value, key=a|b, key!=v, \"phrase\" or word. "
                                   "e.g. 'event=dialer.call_blocked team=West-2'.")
    service: str | None
    start: datetime | None = Field(description="ISO timestamp (UTC unless offset given).")
    end: datetime | None
    level: str | None = Field(description="Minimum level: DEBUG, INFO, WARNING, ERROR.")
    limit: int = Field(ge=1, le=500, description="Max records (default 100).")


@tool(name="search_logs", tier=ToolTier.read, input_model=SearchLogsIn,
      description="Search CollectPro application logs (staging). Returns matching records plus counts by event.")
def search_logs(ctx: ToolContext, inp: SearchLogsIn) -> ToolResult:
    recs = ctx.adapters.logs.search(inp.query, service=inp.service, start=inp.start, end=inp.end, level=inp.level,
                                    limit=inp.limit)
    rows = [r.model_dump(mode="json") for r in recs]
    by_event = Counter(r["event"] for r in rows)
    span = f"{rows[0]['ts']} … {rows[-1]['ts']}" if rows else "-"
    ev = _evidence(ctx, EvidenceKind.logs,
                   f"Logs “{inp.query[:120]}”: {len(rows)} records ({span}); top events "
                   + ", ".join(f"{e}×{n}" for e, n in by_event.most_common(5)), {"query": inp.model_dump(mode="json"),
                                                                                 "records": rows[:200]})
    return ToolResult(content={"count": len(rows), "by_event": dict(by_event), "records": rows,
                               "evidence_id": str(ev.id)}, evidence_id=ev.id)


# ---------------------------------------------------------------- API
class KeyValue(BaseModel):
    name: str
    value: str


class CallApiIn(BaseModel):
    path: str = Field(description="App path, e.g. /dashboard/collections or /dialer/can-call. GET only; /admin "
                                  "is not available here (use read_config).")
    params: list[KeyValue] = Field(description="Query parameters as name/value pairs (may be empty).")


@tool(name="call_api", tier=ToolTier.read, input_model=CallApiIn,
      description="Call the CollectPro HTTP API on STAGING (GET only) and record the response as evidence.")
def call_api(ctx: ToolContext, inp: CallApiIn) -> ToolResult:
    try:
        params = {p.name: p.value for p in inp.params}
        resp = ctx.adapters.app_api.call("GET", inp.path, params, env=Env.staging)
    except (PermissionError, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    body = json.dumps(resp.get("body"), default=str)
    ev = _evidence(ctx, EvidenceKind.api, f"GET {inp.path} {params} → {resp.get('status')}: {body[:300]}",
                   {"request": inp.model_dump(mode="json"), "response": resp})
    return ToolResult(content={**resp, "evidence_id": str(ev.id)}, evidence_id=ev.id)


# ---------------------------------------------------------------- SQL
class SqlIn(BaseModel):
    sql: str = Field(description="One SELECT/WITH statement on the CollectPro DB. Use v_customers (masked) not "
                                 "customers. Timestamps are timestamptz; IST = AT TIME ZONE 'Asia/Kolkata'.")
    unmasked: bool = Field(description="Request unmasked PII (engineers only; audited). Default false.")


@tool(name="run_sql_readonly", tier=ToolTier.read, input_model=SqlIn,
      description="Run a read-only SQL query (5 s timeout, row limit, read-only role, masked PII by default).")
def run_sql_readonly(ctx: ToolContext, inp: SqlIn) -> ToolResult:
    try:
        res = ctx.adapters.sql.query(inp.sql, unmasked=inp.unmasked, limit=200)
    except ValueError as exc:  # SqlRejected is a ValueError
        raise ToolError(f"query rejected: {exc}") from exc
    rows = res.get("rows") or []
    ev = _evidence(ctx, EvidenceKind.sql,
                   f"SQL ({len(rows)} rows{', truncated' if res.get('truncated') else ''}): {inp.sql[:300]}"
                   + (f" → first row {json.dumps(rows[0], default=str)[:200]}" if rows else ""),
                   {"sql": inp.sql, "unmasked": inp.unmasked, "result": res})
    return ToolResult(content={**res, "evidence_id": str(ev.id)}, evidence_id=ev.id)


# ---------------------------------------------------------------- config
class ReadConfigIn(BaseModel):
    key: str = Field(description="e.g. calling_policy.window_end, messaging.default_template.")
    scope: str = Field(description="global, or team:<name> (e.g. team:West-2).")


@tool(name="read_config", tier=ToolTier.read, input_model=ReadConfigIn,
      description="Read a CollectPro configuration value on staging.")
def read_config(ctx: ToolContext, inp: ReadConfigIn) -> ToolResult:
    res = ctx.adapters.config.read(inp.key, inp.scope, env=Env.staging)
    # Recorded as `api` evidence: reading config is not a config change (only applied changes count as
    # `config` evidence for the resolution guard).
    ev = _evidence(ctx, EvidenceKind.api, f"Config {inp.key} [{inp.scope}] on staging = "
                                          f"{json.dumps(res.get('value'), default=str)[:200]}", res)
    return ToolResult(content={**res, "evidence_id": str(ev.id)}, evidence_id=ev.id)


# ---------------------------------------------------------------- hypotheses & evidence
class AddHypothesisIn(BaseModel):
    statement: str = Field(description="A falsifiable cause, e.g. 'payments are bucketed by UTC date not IST'.")
    confidence: float = Field(ge=0, le=1)


@tool(name="add_hypothesis", tier=ToolTier.case_write, input_model=AddHypothesisIn,
      description="Add a root-cause hypothesis to test.")
def add_hypothesis(ctx: ToolContext, inp: AddHypothesisIn) -> ToolResult:
    h = Hypothesis(case_id=ctx.case_id, statement=inp.statement, confidence=inp.confidence,
                   status=HypothesisStatus.open.value)
    ctx.db.add(h)
    ctx.db.flush()
    ctx.emit("investigation.updated", {"hypothesis_id": str(h.id), "status": h.status})
    return ToolResult(content={"hypothesis_id": str(h.id)})


class UpdateHypothesisIn(BaseModel):
    id: UUID
    status: HypothesisStatus
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[UUID] = Field(description="Evidence supporting/refuting it (linked to the hypothesis).")


@tool(name="update_hypothesis", tier=ToolTier.case_write, input_model=UpdateHypothesisIn,
      description="Mark a hypothesis supported or refuted (or keep open) with a new confidence, linking evidence.")
def update_hypothesis(ctx: ToolContext, inp: UpdateHypothesisIn) -> ToolResult:
    from resolve.core.models import Evidence

    h = ctx.db.get(Hypothesis, inp.id)
    if h is None or h.case_id != ctx.case_id:
        raise ToolError("hypothesis not found on this case")
    if inp.status != HypothesisStatus.open and not inp.evidence_ids:
        raise ToolError("supported/refuted needs at least one evidence id — never claim a root cause without "
                        "evidence")
    for eid in inp.evidence_ids:
        ev = ctx.db.get(Evidence, eid)
        if ev is None or ev.case_id != ctx.case_id:
            raise ToolError(f"evidence {eid} not found on this case")
        if ev.hypothesis_id is None:
            ev.hypothesis_id = h.id
    h.status, h.confidence = inp.status.value, inp.confidence
    ctx.db.flush()
    ctx.turn.note("new_information")
    ctx.emit("investigation.updated", {"hypothesis_id": str(h.id), "status": h.status})
    return ToolResult(content={"hypothesis_id": str(h.id), "status": h.status, "confidence": h.confidence})


class AddEvidenceIn(BaseModel):
    kind: Literal["logs", "sql", "api", "code", "test", "user"]
    summary: str = Field(description="What the evidence shows, concretely (numbers, ids).")
    details: list[KeyValue] = Field(description="Supporting details as name/value pairs (may be empty).")
    hypothesis_id: UUID | None


@tool(name="add_evidence", tier=ToolTier.case_write, input_model=AddEvidenceIn,
      description="Record a finding as evidence (e.g. a calculation over earlier results), optionally linked to a "
                  "hypothesis. Investigation tools already record their own results.")
def add_evidence_tool(ctx: ToolContext, inp: AddEvidenceIn) -> ToolResult:
    if inp.hypothesis_id:
        h = ctx.db.get(Hypothesis, inp.hypothesis_id)
        if h is None or h.case_id != ctx.case_id:
            raise ToolError("hypothesis not found on this case")
    ev = _evidence(ctx, EvidenceKind(inp.kind), inp.summary, {d.name: d.value for d in inp.details}, inp.hypothesis_id)
    return ToolResult(content={"evidence_id": str(ev.id)}, evidence_id=ev.id)


class FrameProblemIn(BaseModel):
    expected: str = Field(description="Expected behaviour, with its source (rule, doc, requester).")
    actual: str = Field(description="Actual behaviour, with a concrete example.")
    scope: str = Field(description="Who/what is affected (teams, screens, accounts).")
    impact: str = Field(description="Business impact: money, customers, compliance, deadlines.")
    time_window: str = Field(description="Since when / which dates.")


@tool(name="frame_problem", tier=ToolTier.case_write, input_model=FrameProblemIn,
      description="Frame the problem: expected vs actual, scope, impact, time window (stored as facts).")
def frame_problem(ctx: ToolContext, inp: FrameProblemIn) -> ToolResult:
    ids = {}
    for key, value in (("expected_behaviour", inp.expected), ("actual_behaviour", inp.actual),
                       ("scope", inp.scope), ("impact", inp.impact), ("time_window", inp.time_window)):
        f = upsert_fact(ctx.db, ctx.case_id, key=key, value=value, source=FactSource.agent_inference.value,
                        confidence=0.8)
        ids[key] = str(f.id)
    ctx.turn.note("new_information")
    ctx.emit("understanding.updated", {"what": "frame"})
    return ToolResult(content={"fact_ids": ids})
