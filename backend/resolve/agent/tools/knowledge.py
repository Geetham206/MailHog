"""Knowledge tools (F-0, F-1, F-5, F-7): hybrid search with authority/stale flags and conflict notes,
business rule lookup. Knowledge reads are recorded as evidence of kind `knowledge`."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from resolve.agent.common import add_evidence
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.core.enums import EvidenceKind, KnowledgeKind, ToolTier
from resolve.core.logging import get_logger
from resolve.knowledge import business_rules as br
from resolve.knowledge.search import KnowledgeHit
from resolve.knowledge.search import search as kb_search

AUTHORITY_NAMES = {100: "business rule", 80: "approved PRD", 60: "product doc", 50: "runbook",
                   40: "resolved bug record", 30: "ticket/comment", 20: "feedback", 10: "chat statement"}


def _rule_dict(r) -> dict:
    return {"code": r.code, "title": r.title, "statement": r.statement, "domain": r.domain, "params": r.params,
            "tags": list(r.tags or []), "owner_role": r.owner_role, "version": r.version,
            "effective_from": str(r.effective_from), "effective_to": str(r.effective_to) if r.effective_to else None}


def conflict_note(hits: list[KnowledgeHit]) -> str | None:
    """Flag when the result set mixes sources of different authority/currency on the same topic, so the
    agent cites both and surfaces the conflict instead of silently picking one."""
    if len(hits) < 2:
        return None
    top = hits[: min(len(hits), 5)]
    authorities = {h.authority for h in top}
    stale = [h for h in top if h.stale]
    if len(authorities) < 2 and not stale:
        return None
    ranked = sorted(top, key=lambda h: (h.authority, h.effective_from or date.min), reverse=True)
    lines = [f"{h.title} — {AUTHORITY_NAMES.get(h.authority, h.authority)} (authority {h.authority}), "
             f"effective {h.effective_from}{' → ' + str(h.effective_to) if h.effective_to else ''}"
             f"{', STALE (owner ' + (h.owner or '?') + ')' if h.stale else ''}" for h in ranked]
    return ("These sources may disagree. Cite both sides; prefer higher authority, then the more recent "
            "effective date; flag stale items to their owner (add_open_question with ask_to_role). Ranked: "
            + " | ".join(lines))

log = get_logger(__name__)


class SearchKnowledgeIn(BaseModel):
    query: str
    kinds: list[KnowledgeKind] | None = Field(description="Restrict to kinds (resolved_bug, doc, prd, "
                                                          "business_rule, runbook, feedback); null = all.")
    as_of: date | None = Field(description="Only items effective on this date (YYYY-MM-DD); null = no filter.")


@tool(name="search_knowledge", tier=ToolTier.read, input_model=SearchKnowledgeIn,
      description="Search the knowledge base (business rules, PRDs, docs, runbooks, resolved bugs). Each hit "
                  "carries authority and stale flags; mixed-authority results include a conflict_note.")
def search_knowledge(ctx: ToolContext, inp: SearchKnowledgeIn) -> ToolResult:
    try:
        with ctx.db.begin_nested():  # savepoint: a failed search must not poison the tool's transaction
            hits = kb_search(ctx.db, inp.query, kinds=inp.kinds, as_of=inp.as_of, k=8)
    except Exception as exc:  # noqa: BLE001 - graceful degradation (S4 hardening, T-8)
        log.exception("knowledge search unavailable")
        return ToolResult(content={
            "hits": [], "knowledge_unavailable": True,
            "note": f"knowledge_unavailable: the knowledge base could not be searched ({exc.__class__.__name__}). "
                    "Continue with other evidence, say in your reply that knowledge was unavailable, and do not "
                    "assume a business rule or runbook does not exist."})
    note = conflict_note(hits)
    out = {"hits": [h.model_dump(mode="json") for h in hits], "conflict_note": note}
    ev = add_evidence(ctx.db, ctx.case_id, kind=EvidenceKind.knowledge,
                      summary=f"Knowledge search “{inp.query[:120]}”: " + (
                          "; ".join(f"{h.title} (auth {h.authority}{', stale' if h.stale else ''})" for h in hits[:5])
                          or "no hits") + (" — sources conflict" if note else ""),
                      payload={"query": inp.query, "hit_ids": [str(h.id) for h in hits], "conflict_note": note},
                      tool_call_id=ctx.tool_call_id)
    out["evidence_id"] = str(ev.id)
    return ToolResult(content=out, evidence_id=ev.id)


class GetRuleIn(BaseModel):
    code: str = Field(description="Business rule code, e.g. BR-COMP-007.")


@tool(name="get_business_rule", tier=ToolTier.read, input_model=GetRuleIn,
      description="Fetch one business rule (authority 100) by code, including params, tags and owner.")
def get_business_rule(ctx: ToolContext, inp: GetRuleIn) -> ToolResult:
    rule = br.get_rule(ctx.db, inp.code.strip().upper())
    if rule is None:
        raise ToolError(f"no business rule {inp.code}")
    ev = add_evidence(ctx.db, ctx.case_id, kind=EvidenceKind.knowledge,
                      summary=f"Business rule {rule.code} v{rule.version}: {rule.statement[:400]}",
                      payload=_rule_dict(rule), tool_call_id=ctx.tool_call_id)
    return ToolResult(content={**_rule_dict(rule), "evidence_id": str(ev.id)}, evidence_id=ev.id)


class RulesForDomainIn(BaseModel):
    domain: str = Field(description="e.g. dialer, payments, data, messaging.")
    as_of: date | None


@tool(name="rules_for_domain", tier=ToolTier.read, input_model=RulesForDomainIn,
      description="List the business rules for a domain (optionally effective on a date).")
def rules_for_domain(ctx: ToolContext, inp: RulesForDomainIn) -> ToolResult:
    rules = br.rules_for_domain(ctx.db, inp.domain.strip().lower(), as_of=inp.as_of)
    return ToolResult(content={"domain": inp.domain, "rules": [_rule_dict(r) for r in rules]})
