"""Learning tools (F-6, F-7): record a reusable lesson, flag conflicting knowledge for its owner."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from uuid import UUID

from pydantic import BaseModel, Field

from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.core.enums import KnowledgeKind, ToolTier
from resolve.knowledge import feedback_examples
from resolve.knowledge.search import upsert_item


class LessonIn(BaseModel):
    text: str = Field(description="A reusable, specific lesson (what to check first next time and why), not a "
                                  "case summary.")


@tool(name="record_lesson", tier=ToolTier.case_write, input_model=LessonIn,
      description="Store a lesson learned as feedback-kind knowledge (authority 20). It is retrieved for similar "
                  "future cases.")
def record_lesson(ctx: ToolContext, inp: LessonIn) -> ToolResult:
    text = inp.text.strip()
    if len(text) < 20:
        raise ToolError("write the lesson as a full sentence")
    case = ctx.case
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    item_id = upsert_item(ctx.db, kind=KnowledgeKind.feedback, title=f"Lesson (CASE-{case.number}): {text[:90]}",
                          content=text, source=f"lesson:CASE-{case.number}:{digest}", authority=20, owner="eng_lead",
                          effective_from=date.today(), meta={"case_id": str(case.id), "recorded_by": "agent"},
                          review_due_at=date.today() + timedelta(days=180))
    ctx.audit("knowledge.lesson_recorded", {"knowledge_item_id": str(item_id), "text": text[:500]})
    return ToolResult(content={"knowledge_item_id": str(item_id)})


class FlagConflictIn(BaseModel):
    item_ids: list[UUID] = Field(description="Two or more knowledge item ids (from search_knowledge) that disagree.")
    explanation: str = Field(description="What they disagree on, quoting both.")


@tool(name="flag_knowledge_conflict", tier=ToolTier.case_write, input_model=FlagConflictIn,
      description="Flag knowledge items that contradict each other: records feedback and asks the owner of the "
                  "higher-authority item to confirm which is right. Still cite both to the user meanwhile.")
def flag_knowledge_conflict(ctx: ToolContext, inp: FlagConflictIn) -> ToolResult:
    try:
        res = feedback_examples.flag_conflict(ctx.db, case_id=ctx.case_id, item_ids=inp.item_ids,
                                              explanation=inp.explanation, user=ctx.acting_user)
    except (feedback_examples.FeedbackError, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    return ToolResult(content=res)
