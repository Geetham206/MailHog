"""Pydantic request/response models for the S1 endpoints."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(ORM):
    id: UUID
    email: str
    name: str
    role: str
    team: str | None = None
    is_active: bool


class LoginIn(BaseModel):
    email: str
    password: str


class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CaseCreateIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class CaseOut(ORM):
    id: UUID
    number: int
    display_id: str
    title: str
    requester_id: UUID
    owner_id: UUID | None = None
    status: str
    type: str
    priority: str | None = None
    severity: str | None = None
    summary: str | None = None
    sufficiency_score: float | None = None
    duplicate_of_id: UUID | None = None
    tokens_used: int
    cost_usd: Decimal
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    classification_label: str | None = None
    classification_confidence: float | None = None


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)


class MessageOut(ORM):
    id: UUID
    case_id: UUID
    author_type: str
    author_id: UUID | None = None
    body: str
    meta: dict[str, Any] = {}
    created_at: datetime


class WatcherIn(BaseModel):
    user_id: UUID


class WatcherOut(BaseModel):
    case_id: UUID
    user_id: UUID
    added: bool


class AuditEventOut(ORM):
    id: int
    ts: datetime
    actor_type: str
    actor_id: UUID | None = None
    case_id: UUID | None = None
    action: str
    payload: dict[str, Any]
    prev_hash: str
    hash: str


class AuditVerifyOut(BaseModel):
    ok: bool
    first_bad_id: int | None = None
    count: int


class ApprovalOut(ORM):
    id: UUID
    group_id: UUID
    case_id: UUID
    subject_type: str
    subject_id: UUID | None = None
    payload: dict[str, Any]
    required_role: str
    approver_id: UUID | None = None
    status: str
    comment: str | None = None
    due_at: datetime
    created_at: datetime
    decided_at: datetime | None = None


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str | None = None


class DecisionOut(BaseModel):
    approval: ApprovalOut
    group_outcome: Literal["pending", "approved", "rejected"]


class KnowledgeItemOut(BaseModel):
    id: UUID
    kind: str
    title: str
    snippet: str
    source: str
    authority: int
    owner: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    review_due_at: date | None = None
    stale: bool
    score: float | None = None


class KnowledgeUploadIn(BaseModel):
    markdown: str = Field(min_length=1)
    source: str | None = None


class KnowledgeUploadOut(BaseModel):
    job_id: UUID
    status: str = "queued"


class BusinessRuleOut(ORM):
    id: UUID
    code: str
    title: str
    statement: str
    domain: str
    params: dict[str, Any]
    tags: list[str]
    owner_role: str
    version: int
    effective_from: date
    effective_to: date | None = None
