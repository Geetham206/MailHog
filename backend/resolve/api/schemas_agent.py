"""Response/request models for the Session 2 endpoints (understanding, classification, investigation, usage)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class FactOut(ORM):
    id: UUID
    key: str
    value: str
    source: str
    evidence_id: UUID | None = None
    confidence: float
    superseded_by_id: UUID | None = None
    created_at: datetime


class QuestionOut(ORM):
    id: UUID
    question: str
    why: str | None = None
    blocking: bool
    asked_to_user_id: UUID | None = None
    status: str
    answer_fact_id: UUID | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class AssumptionOut(ORM):
    id: UUID
    statement: str
    status: str
    evidence_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class UnderstandingOut(BaseModel):
    facts: list[FactOut]
    open_questions: list[QuestionOut]
    assumptions: list[AssumptionOut]
    sufficiency_score: float | None = None


class ClassificationOut(ORM):
    id: UUID
    version: int
    label: str
    confidence: float
    rationale: str
    evidence_ids: list[UUID]
    alternatives: list[dict[str, Any]]
    created_by: str
    created_by_user_id: UUID | None = None
    created_at: datetime


class OverrideIn(BaseModel):
    label: Literal["bug", "feature", "enhancement", "config_ops", "duplicate"]
    reason: str = Field(min_length=3, max_length=4000)


class HypothesisOut(ORM):
    id: UUID
    statement: str
    status: str
    confidence: float
    created_at: datetime
    updated_at: datetime


class EvidenceOut(ORM):
    id: UUID
    hypothesis_id: UUID | None = None
    kind: str
    summary: str
    payload: dict[str, Any]
    tool_call_id: UUID | None = None
    created_at: datetime


class FixAttemptOut(ORM):
    id: UUID
    attempt_no: int
    branch: str
    hypothesis_ids: list[UUID]
    diff: str | None = None
    test_command: str | None = None
    test_output: str | None = None
    result: str
    failure_analysis: str | None = None
    refuted_assumption: str | None = None
    pr_url: str | None = None
    created_at: datetime


class EscalationOut(ORM):
    id: UUID
    to_role: str
    to_user_id: UUID | None = None
    report: dict[str, Any]
    report_markdown: str
    status: str
    created_at: datetime


class InvestigationOut(BaseModel):
    hypotheses: list[HypothesisOut]
    evidence: list[EvidenceOut]
    fix_attempts: list[FixAttemptOut]
    escalations: list[EscalationOut]


class ToolCallOut(ORM):
    id: UUID
    job_id: UUID | None = None
    tool_name: str
    tier: str
    input: dict[str, Any]
    output_summary: str | None = None
    output: dict[str, Any] | None = None
    status: str
    approval_id: UUID | None = None
    latency_ms: int
    created_at: datetime


class UsageByPurpose(BaseModel):
    purpose: str
    calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal
    p50_latency_ms: float | None = None   # S4 (additive)
    p95_latency_ms: float | None = None   # S4 (additive)


class UsageOut(BaseModel):
    case_id: UUID
    tokens_used: int
    cost_usd: Decimal
    budget_usd: float
    llm_calls: int
    llm_errors: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    by_purpose: list[UsageByPurpose]
    tool_calls: int
    tool_calls_by_status: dict[str, int]
