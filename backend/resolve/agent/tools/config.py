"""Config/ops tools (C-11, S-3): propose configuration changes and runbook actions through approvals, and
resolve not-a-bug cases by explaining intended behaviour with a citation. Nothing is applied here: the
`approval_decided` handler applies an approved payload to staging (production is impossible)."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from resolve.agent.common import add_evidence, post_message
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.agent.tools.observability import KeyValue
from resolve.core import case_state
from resolve.core.enums import ApprovalSubject, AuthorType, CaseStatus, Env, EvidenceKind, Role, ToolTier
from resolve.core.models import KnowledgeItem
from resolve.knowledge import business_rules as br


def _parse_value(raw: str, value_type: str):
    if value_type == "string":
        return raw
    if value_type == "number":
        try:
            return int(raw) if raw.strip().lstrip("-").isdigit() else float(raw)
        except ValueError as exc:
            raise ToolError(f"new_value {raw!r} is not a number") from exc
    if value_type == "boolean":
        if raw.strip().lower() not in ("true", "false"):
            raise ToolError("boolean new_value must be 'true' or 'false'")
        return raw.strip().lower() == "true"
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise ToolError(f"new_value is not valid JSON: {exc}") from exc


def _to_awaiting(ctx: ToolContext, reason: str) -> str | None:
    case = ctx.case
    if case.status == CaseStatus.awaiting_approval.value:
        return case.status
    if case_state.can_transition(case.status, CaseStatus.awaiting_approval):
        case_state.transition(ctx.db, case, CaseStatus.awaiting_approval, actor_type=AuthorType.agent.value,
                              reason=reason)
        ctx.turn.note("status_changed")
        return case.status
    return None


class ProposeConfigIn(BaseModel):
    key: str = Field(description="Config key, e.g. calling_policy.window_end or messaging.default_template.")
    scope: str = Field(description="global or team:<name>.")
    new_value: str = Field(description="The new value as text (e.g. '19:00', 'payment_reminder_v2').")
    value_type: Literal["string", "number", "boolean", "json"]
    env: Literal["staging", "sandbox", "production"] = Field(description="Target environment (staging). Production "
                                                                         "changes are never made by the agent.")
    rationale: str = Field(description="Why, with evidence and the rule that justifies it.")
    business_rule_codes: list[str] = Field(description="Business rules involved (compliance-tagged rules add the "
                                                       "compliance officer as approver).")
    requester_update: str = Field(description="Plain-language note to the requester about the proposed change and "
                                              "who must approve it.")


@tool(name="propose_config_change", tier=ToolTier.approval_required, input_model=ProposeConfigIn,
      handles_approval=True, approval_subject=ApprovalSubject.config_change,
      description="Propose a configuration change. Creates an approval request (Ops Manager; plus Compliance "
                  "Officer when a compliance-tagged rule is involved) with the exact change and current value; it is "
                  "applied to staging only after approval. Moves the case to awaiting_approval and ends your turn.")
def propose_config_change(ctx: ToolContext, inp: ProposeConfigIn) -> ToolResult:
    env = Env(inp.env)
    if env == Env.production:  # the Policy Gate denies this first; defence in depth
        raise ToolError("production changes are never made by the agent")
    for code in inp.business_rule_codes:
        if br.get_rule(ctx.db, code.strip().upper()) is None:
            raise ToolError(f"unknown business rule {code}")
    value = _parse_value(inp.new_value, inp.value_type)
    try:
        current = ctx.adapters.config.read(inp.key, inp.scope, env=env)
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"cannot read the current value of {inp.key} [{inp.scope}]: {exc}") from exc
    if not current.get("found", True):
        raise ToolError(f"config {inp.key} [{inp.scope}] does not exist on {env.value}")
    if current.get("value") == value:
        raise ToolError(f"{inp.key} [{inp.scope}] is already {value!r}; nothing to change")
    case = ctx.case
    payload = {"key": inp.key, "scope": inp.scope, "new_value": value, "old_value": current.get("value"),
               "env": env.value, "rationale": inp.rationale,
               "business_rule_codes": [c.strip().upper() for c in inp.business_rule_codes],
               "summary": (f"CASE-{case.number}: set {inp.key} [{inp.scope}] on {env.value} from "
                           f"{current.get('value')!r} to {value!r}. {inp.rationale[:300]}")}
    roles = ctx.approval_roles if ctx.approval_required and ctx.approval_roles else [Role.ops_manager]
    gid = ctx.request_approval(ApprovalSubject.config_change, payload, roles=roles)
    status = _to_awaiting(ctx, f"config change proposed: {inp.key} [{inp.scope}]")
    post_message(ctx.db, case, inp.requester_update.strip(),
                 meta={"kind": "approval_requested", "approval_group_id": str(gid)})
    return ToolResult(content={"status": "approval_requested", "group_id": str(gid),
                               "approver_roles": [Role(r).value for r in roles], "change": payload,
                               "case_status": status or case.status}, end_turn=True)


# Runbook actions that map to an automatable config change (everything else is a manual step).
RUNBOOK_ACTIONS = {
    "switch_default_template": {
        "key": "messaging.default_template", "scope": "global", "param": "template",
        "doc": "WhatsApp template rejected → switch messaging.default_template to an APPROVED template "
               "(param template)."},
}


class RunbookIn(BaseModel):
    runbook_id: str = Field(description="Runbook knowledge source or slug, e.g. whatsapp_template_rejected.")
    action: Literal["switch_default_template", "manual_step"]
    params: list[KeyValue] = Field(description="Action parameters, e.g. template=payment_reminder_v2.")
    rationale: str
    requester_update: str = Field(description="Plain-language note to the requester.")


@tool(name="run_runbook_action", tier=ToolTier.approval_required, input_model=RunbookIn, handles_approval=True,
      approval_subject=ApprovalSubject.runbook_action,
      description="Request a runbook action through an Ops Manager approval. 'switch_default_template' (param "
                  "template) maps to a staging config change of messaging.default_template; 'manual_step' asks ops to "
                  "perform a documented step. Ends your turn.")
def run_runbook_action(ctx: ToolContext, inp: RunbookIn) -> ToolResult:
    slug = inp.runbook_id.strip().lower()
    rb = ctx.db.execute(select(KnowledgeItem).where(KnowledgeItem.kind == "runbook",
                                                    KnowledgeItem.source.ilike(f"%{slug}%")).limit(1)).scalar_one_or_none()
    if rb is None:
        raise ToolError(f"no runbook matching {inp.runbook_id!r}; search_knowledge(kinds=['runbook']) first")
    params = {p.name: p.value for p in inp.params}
    case = ctx.case
    payload: dict = {"runbook_id": rb.source, "runbook_title": rb.title, "action": inp.action, "params": params,
                     "rationale": inp.rationale}
    if inp.action in RUNBOOK_ACTIONS:
        spec = RUNBOOK_ACTIONS[inp.action]
        value = params.get(spec["param"])
        if not value:
            raise ToolError(f"action {inp.action} needs param {spec['param']}")
        current = ctx.adapters.config.read(spec["key"], spec["scope"], env=Env.staging)
        payload["config_change"] = {"key": spec["key"], "scope": spec["scope"], "new_value": value,
                                    "old_value": current.get("value"), "env": Env.staging.value}
        payload["summary"] = (f"CASE-{case.number}: runbook “{rb.title}” — set {spec['key']} from "
                              f"{current.get('value')!r} to {value!r} on staging. {inp.rationale[:300]}")
    else:
        payload["summary"] = f"CASE-{case.number}: runbook “{rb.title}” manual step — {inp.rationale[:300]}"
    roles = ctx.approval_roles if ctx.approval_required and ctx.approval_roles else [Role.ops_manager]
    gid = ctx.request_approval(ApprovalSubject.runbook_action, payload, roles=roles)
    status = _to_awaiting(ctx, f"runbook action requested: {inp.action}")
    post_message(ctx.db, case, inp.requester_update.strip(),
                 meta={"kind": "approval_requested", "approval_group_id": str(gid)})
    return ToolResult(content={"status": "approval_requested", "group_id": str(gid), "payload": payload,
                               "case_status": status or case.status}, end_turn=True)


class ExplainIn(BaseModel):
    rule_code: str = Field(description="The business rule that makes the behaviour intended, e.g. BR-COMP-007.")
    explanation: str = Field(description="Plain-language explanation for the requester citing the rule.")
    exception_process: str | None = Field(description="How to request an exception / who owns the rule, if any.")


@tool(name="explain_intended_behaviour", tier=ToolTier.case_write, input_model=ExplainIn,
      description="Resolve a not-a-defect case: record the governing rule as knowledge evidence and post the "
                  "explanation (with citation and exception process) to the requester.")
def explain_intended_behaviour(ctx: ToolContext, inp: ExplainIn) -> ToolResult:
    rule = br.get_rule(ctx.db, inp.rule_code.strip().upper())
    if rule is None:
        raise ToolError(f"no business rule {inp.rule_code}")
    ev = add_evidence(ctx.db, ctx.case_id, kind=EvidenceKind.knowledge,
                      summary=f"Intended behaviour per {rule.code} v{rule.version}: {rule.statement[:500]}",
                      payload={"rule_code": rule.code, "version": rule.version, "explanation": inp.explanation,
                               "exception_process": inp.exception_process}, tool_call_id=ctx.tool_call_id)
    text = inp.explanation.strip()
    if rule.code not in text:
        text += f"\n\n_Source: business rule {rule.code} — {rule.title} (owner: {rule.owner_role.replace('_', ' ')})._"
    if inp.exception_process:
        text += f"\n\n{inp.exception_process.strip()}"
    msg = post_message(ctx.db, ctx.case, text, meta={"kind": "intended_behaviour", "rule_code": rule.code,
                                                     "evidence_id": str(ev.id)})
    ctx.turn.note("new_information")
    return ToolResult(content={"evidence_id": str(ev.id), "message_id": str(msg.id),
                               "next": "re-classify if needed and move the case on (resolved is allowed with this "
                                       "knowledge evidence)"}, evidence_id=ev.id)
