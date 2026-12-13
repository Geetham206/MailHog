"""GET /cases/{id}/tool-calls; GET /cases/{id}/usage (Session 2)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from resolve.api.deps import current_user, get_case_or_404, get_db
from resolve.api.schemas_agent import ToolCallOut, UsageByPurpose, UsageOut
from resolve.core.models import LlmCall, ToolCall, User
from resolve.core.settings import get_settings

router = APIRouter(tags=["usage"])


@router.get("/cases/{case_id}/tool-calls", response_model=list[ToolCallOut])
def list_tool_calls(case_id: UUID, limit: int = Query(default=200, le=1000), tool: str | None = None,
                    db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)):
    case = get_case_or_404(db, case_id, user)
    stmt = select(ToolCall).where(ToolCall.case_id == case.id)
    if tool:
        stmt = stmt.where(ToolCall.tool_name == tool)
    rows = db.execute(stmt.order_by(ToolCall.created_at.desc()).limit(limit)).scalars().all()
    return [ToolCallOut.model_validate(r) for r in rows]


@router.get("/cases/{case_id}/usage", response_model=UsageOut)
def get_usage(case_id: UUID, db: Session = Depends(get_db, scope="function"), user: User = Depends(current_user)):
    case = get_case_or_404(db, case_id, user)
    rows = db.execute(
        select(LlmCall.purpose, func.count(), func.coalesce(func.sum(LlmCall.input_tokens), 0),
               func.coalesce(func.sum(LlmCall.output_tokens), 0), func.coalesce(func.sum(LlmCall.cache_read_tokens), 0),
               func.coalesce(func.sum(LlmCall.cache_write_tokens), 0), func.coalesce(func.sum(LlmCall.cost_usd), 0),
               func.percentile_cont(0.5).within_group(LlmCall.latency_ms),
               func.percentile_cont(0.95).within_group(LlmCall.latency_ms))
        .where(LlmCall.case_id == case.id).group_by(LlmCall.purpose).order_by(LlmCall.purpose)
    ).all()
    by_purpose = [UsageByPurpose(purpose=p, calls=n, input_tokens=i, output_tokens=o, cache_read_tokens=cr,
                                 cache_write_tokens=cw, cost_usd=Decimal(c),
                                 p50_latency_ms=float(l50) if l50 is not None else None,
                                 p95_latency_ms=float(l95) if l95 is not None else None)
                  for p, n, i, o, cr, cw, c, l50, l95 in rows]
    errors = db.execute(select(func.count()).select_from(LlmCall)
                        .where(LlmCall.case_id == case.id, LlmCall.status == "error")).scalar() or 0
    tc = dict(db.execute(select(ToolCall.status, func.count()).where(ToolCall.case_id == case.id)
                         .group_by(ToolCall.status)).all())
    return UsageOut(
        case_id=case.id, tokens_used=case.tokens_used, cost_usd=case.cost_usd,
        budget_usd=float(get_settings().case_cost_budget_usd),
        llm_calls=sum(b.calls for b in by_purpose), llm_errors=errors,
        input_tokens=sum(b.input_tokens for b in by_purpose), output_tokens=sum(b.output_tokens for b in by_purpose),
        cache_read_tokens=sum(b.cache_read_tokens for b in by_purpose),
        cache_write_tokens=sum(b.cache_write_tokens for b in by_purpose),
        by_purpose=by_purpose, tool_calls=sum(tc.values()), tool_calls_by_status=tc,
    )
