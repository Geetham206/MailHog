"""Escalation tool (C-9): hand the case to a human role with a complete Investigation Report built from the
case record. Still allowed when the budget is exhausted."""

from __future__ import annotations

from pydantic import BaseModel, Field

from resolve.agent.escalation_report import create_escalation
from resolve.agent.registry import ToolContext, ToolResult, tool
from resolve.core.enums import Role, ToolTier


class EscalateIn(BaseModel):
    to_role: Role = Field(description="Usually engineer or eng_lead; ops_manager / product_manager / "
                                      "compliance_officer for their domains.")
    summary: str = Field(description="What the problem is, what you established, why you are escalating.")
    recommended_next_step: str = Field(description="The concrete next step you recommend for the receiver.")
    suspected_area: str | None = Field(description="Suspected code area / system / upstream party.")
    suggested_owner: str | None = Field(description="Team or person best placed to own it (e.g. Payments team).")
    requester_message: str | None = Field(description="Plain-language note to the requester about what happens "
                                                      "next (a default is used if null).")


@tool(name="escalate", tier=ToolTier.case_write, input_model=EscalateIn,
      description="Escalate to a human role with a full Investigation Report (summary, expected/actual, impact, repro, "
                  "hypotheses with evidence, fix attempts with test output and analyses, suspected area/owner, "
                  "recommendation). Sets status escalated, notifies the role, tells the requester. Ends your turn.")
def escalate(ctx: ToolContext, inp: EscalateIn) -> ToolResult:
    esc = create_escalation(ctx.db, ctx.case, to_role=inp.to_role, summary=inp.summary,
                            recommended_next_step=inp.recommended_next_step, suspected_area=inp.suspected_area,
                            owner=inp.suggested_owner, requester_message=inp.requester_message)
    ctx.turn.note("status_changed")
    return ToolResult(content={"escalation_id": str(esc.id), "to_role": esc.to_role, "status": ctx.case.status,
                               "report_chars": len(esc.report_markdown)}, end_turn=True)
