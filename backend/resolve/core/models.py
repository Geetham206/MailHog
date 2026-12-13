"""ORM models: one class per table in CONTRACTS §4 (DB `resolve`).

Conventions: uuid pk default gen_random_uuid(); created_at timestamptz default now();
enum columns are text with CHECK constraints; FKs are ON DELETE RESTRICT.
The schema is created by Alembic revision 0001_initial (hand-written to match this file).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    Sequence,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from resolve.core import enums as E

EMBEDDING_DIM = 384


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------- helpers
def _in_check(column: str, allowed: list[str], name: str) -> CheckConstraint:
    quoted = ", ".join(f"'{v}'" for v in allowed)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


def enum_check(table: str, column: str, enum_cls: type[StrEnum], exclude: tuple[str, ...] = ()) -> CheckConstraint:
    return _in_check(column, [v for v in E.values(enum_cls) if v not in exclude], f"ck_{table}_{column}")


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))


def _fk(target: str, nullable: bool = False) -> Mapped:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete="RESTRICT"), nullable=nullable)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _updated() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def _jsonb(default: str = "'{}'::jsonb", nullable: bool = False) -> Mapped:
    return mapped_column(JSONB, server_default=text(default), nullable=nullable)


UUIDArray = ARRAY(UUID(as_uuid=True))


# ---------------------------------------------------------------- users & cases
class User(Base):
    __tablename__ = "users"
    __table_args__ = (enum_check("users", "role", E.Role),)

    id: Mapped[uuid.UUID] = _pk()
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    team: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    created_at: Mapped[datetime] = _created()


cases_number_seq = Sequence("cases_number_seq")


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (
        enum_check("cases", "status", E.CaseStatus),
        enum_check("cases", "type", E.CaseType),
        _in_check("priority", ["P1", "P2", "P3", "P4"], "ck_cases_priority"),
        Index("ix_cases_status", "status"),
        Index("ix_cases_requester_id", "requester_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    number: Mapped[int] = mapped_column(
        Integer, cases_number_seq, server_default=cases_number_seq.next_value(), unique=True, nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    requester_id: Mapped[uuid.UUID] = _fk("users.id")
    owner_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'new'"))
    type: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'undetermined'"))
    priority: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    sufficiency_score: Mapped[float | None] = mapped_column(Float)
    duplicate_of_id: Mapped[uuid.UUID | None] = _fk("cases.id", nullable=True)
    tokens_used: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), server_default=text("0"), nullable=False)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def display_id(self) -> str:
        return f"CASE-{self.number}"


class CaseWatcher(Base):
    __tablename__ = "case_watchers"
    __table_args__ = (PrimaryKeyConstraint("case_id", "user_id", name="pk_case_watchers"),)

    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        enum_check("messages", "author_type", E.AuthorType),
        Index("ix_messages_case_id_created_at", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    author_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    meta: Mapped[dict] = _jsonb()
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- understanding
class Fact(Base):
    __tablename__ = "facts"
    __table_args__ = (enum_check("facts", "source", E.FactSource), Index("ix_facts_case_id", "case_id"))

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    key: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_id: Mapped[uuid.UUID | None] = _fk("evidence.id", nullable=True)
    confidence: Mapped[float] = mapped_column(Float, server_default=text("1.0"), nullable=False)
    superseded_by_id: Mapped[uuid.UUID | None] = _fk("facts.id", nullable=True)
    created_at: Mapped[datetime] = _created()


class OpenQuestion(Base):
    __tablename__ = "open_questions"
    __table_args__ = (
        enum_check("open_questions", "status", E.QuestionStatus),
        Index("ix_open_questions_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    question: Mapped[str] = mapped_column(Text, nullable=False)
    why: Mapped[str | None] = mapped_column(Text)
    blocking: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    asked_to_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"), nullable=False)
    answer_fact_id: Mapped[uuid.UUID | None] = _fk("facts.id", nullable=True)
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Assumption(Base):
    __tablename__ = "assumptions"
    __table_args__ = (
        enum_check("assumptions", "status", E.AssumptionStatus),
        Index("ix_assumptions_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, server_default=text("'unverified'"), nullable=False)
    evidence_id: Mapped[uuid.UUID | None] = _fk("evidence.id", nullable=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Classification(Base):
    __tablename__ = "classifications"
    __table_args__ = (
        enum_check("classifications", "label", E.CaseType, exclude=("undetermined",)),
        _in_check("created_by", ["agent", "user"], "ck_classifications_created_by"),
        UniqueConstraint("case_id", "version", name="uq_classifications_case_id_version"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids: Mapped[list[uuid.UUID]] = mapped_column(
        UUIDArray, server_default=text("'{}'::uuid[]"), nullable=False
    )
    alternatives: Mapped[list] = _jsonb("'[]'::jsonb")
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- investigation
class Hypothesis(Base):
    __tablename__ = "hypotheses"
    __table_args__ = (
        enum_check("hypotheses", "status", E.HypothesisStatus),
        Index("ix_hypotheses_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, server_default=text("0.5"), nullable=False)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (enum_check("evidence", "kind", E.EvidenceKind), Index("ix_evidence_case_id", "case_id"))

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    hypothesis_id: Mapped[uuid.UUID | None] = _fk("hypotheses.id", nullable=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = _jsonb()
    tool_call_id: Mapped[uuid.UUID | None] = _fk("tool_calls.id", nullable=True)
    created_at: Mapped[datetime] = _created()


class FixAttempt(Base):
    __tablename__ = "fix_attempts"
    __table_args__ = (
        enum_check("fix_attempts", "result", E.FixResult),
        Index("ix_fix_attempts_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    branch: Mapped[str] = mapped_column(Text, nullable=False)
    hypothesis_ids: Mapped[list[uuid.UUID]] = mapped_column(
        UUIDArray, server_default=text("'{}'::uuid[]"), nullable=False
    )
    diff: Mapped[str | None] = mapped_column(Text)
    test_command: Mapped[str | None] = mapped_column(Text)
    test_output: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text, nullable=False)
    failure_analysis: Mapped[str | None] = mapped_column(Text)
    refuted_assumption: Mapped[str | None] = mapped_column(Text)
    pr_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class Escalation(Base):
    __tablename__ = "escalations"
    __table_args__ = (
        enum_check("escalations", "to_role", E.Role),
        _in_check("status", ["open", "acknowledged", "resolved"], "ck_escalations_status"),
        Index("ix_escalations_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    to_role: Mapped[str] = mapped_column(Text, nullable=False)
    to_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    report: Mapped[dict] = _jsonb()
    report_markdown: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"), nullable=False)
    created_at: Mapped[datetime] = _created()


class Validation(Base):
    __tablename__ = "validations"
    __table_args__ = (
        enum_check("validations", "kind", E.ValidationKind),
        enum_check("validations", "result", E.ValidationResult),
        Index("ix_validations_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[str] = mapped_column(Text, server_default=text("'pending'"), nullable=False)
    details: Mapped[dict] = _jsonb()
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- product
class Prd(Base):
    __tablename__ = "prds"
    __table_args__ = (enum_check("prds", "status", E.PrdStatus), Index("ix_prds_case_id", "case_id"))

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    title: Mapped[str] = mapped_column(Text, nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, server_default=text("1"), nullable=False)
    approved_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"), nullable=False)
    created_at: Mapped[datetime] = _created()


class PrdVersion(Base):
    __tablename__ = "prd_versions"
    __table_args__ = (
        enum_check("prd_versions", "author_type", E.AuthorType),
        UniqueConstraint("prd_id", "version", name="uq_prd_versions_prd_id_version"),
    )

    id: Mapped[uuid.UUID] = _pk()
    prd_id: Mapped[uuid.UUID] = _fk("prds.id")
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict] = _jsonb()
    markdown: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    change_reason: Mapped[str | None] = mapped_column(Text)
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    author_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    created_at: Mapped[datetime] = _created()


class Decision(Base):
    __tablename__ = "decisions"
    __table_args__ = (
        enum_check("decisions", "status", E.DecisionStatus),
        UniqueConstraint("prd_id", "code", name="uq_decisions_prd_id_code"),
    )

    id: Mapped[uuid.UUID] = _pk()
    prd_id: Mapped[uuid.UUID] = _fk("prds.id")
    code: Mapped[str] = mapped_column(Text, nullable=False)
    section: Mapped[str | None] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, server_default=text("'proposed'"), nullable=False)
    proposed_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    agreed_by: Mapped[list[uuid.UUID]] = mapped_column(
        UUIDArray, server_default=text("'{}'::uuid[]"), nullable=False
    )
    agreed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_id: Mapped[uuid.UUID | None] = _fk("approvals.id", nullable=True)
    supersedes_id: Mapped[uuid.UUID | None] = _fk("decisions.id", nullable=True)
    superseded_by_id: Mapped[uuid.UUID | None] = _fk("decisions.id", nullable=True)
    created_at: Mapped[datetime] = _created()


class Conflict(Base):
    __tablename__ = "conflicts"
    __table_args__ = (enum_check("conflicts", "status", E.ConflictStatus), Index("ix_conflicts_prd_id", "prd_id"))

    id: Mapped[uuid.UUID] = _pk()
    prd_id: Mapped[uuid.UUID] = _fk("prds.id")
    decision_id: Mapped[uuid.UUID] = _fk("decisions.id")
    conflicting_statement: Mapped[str] = mapped_column(Text, nullable=False)
    raised_by_user_id: Mapped[uuid.UUID] = _fk("users.id")
    parties: Mapped[list[uuid.UUID]] = mapped_column(
        UUIDArray, server_default=text("'{}'::uuid[]"), nullable=False
    )
    evidence: Mapped[list] = _jsonb("'[]'::jsonb")
    options: Mapped[list] = _jsonb("'[]'::jsonb")
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"), nullable=False)
    resolution: Mapped[str | None] = mapped_column(Text)
    resolution_decision_id: Mapped[uuid.UUID | None] = _fk("decisions.id", nullable=True)
    resolved_by_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- approvals, tickets, follow-ups
class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        enum_check("approvals", "subject_type", E.ApprovalSubject),
        enum_check("approvals", "required_role", E.Role),
        enum_check("approvals", "status", E.ApprovalStatus),
        Index("ix_approvals_group_id", "group_id"),
        Index("ix_approvals_status_required_role", "status", "required_role"),
        Index("ix_approvals_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    group_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payload: Mapped[dict] = _jsonb()
    required_role: Mapped[str] = mapped_column(Text, nullable=False)
    approver_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _created()
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        enum_check("tickets", "kind", E.TicketKind),
        enum_check("tickets", "status", E.TicketStatus),
        Index("ix_tickets_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    prd_id: Mapped[uuid.UUID | None] = _fk("prds.id", nullable=True)
    key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    acceptance_criteria: Mapped[list] = _jsonb("'[]'::jsonb")
    status: Mapped[str] = mapped_column(Text, server_default=text("'todo'"), nullable=False)
    assignee_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    parent_id: Mapped[uuid.UUID | None] = _fk("tickets.id", nullable=True)
    prd_section: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class TicketLink(Base):
    __tablename__ = "ticket_links"
    __table_args__ = (
        PrimaryKeyConstraint("from_ticket_id", "to_ticket_id", "kind", name="pk_ticket_links"),
        _in_check("kind", ["blocks", "depends_on", "relates"], "ck_ticket_links_kind"),
    )

    from_ticket_id: Mapped[uuid.UUID] = _fk("tickets.id")
    to_ticket_id: Mapped[uuid.UUID] = _fk("tickets.id")
    kind: Mapped[str] = mapped_column(Text, nullable=False)


class FollowUp(Base):
    __tablename__ = "follow_ups"
    __table_args__ = (
        enum_check("follow_ups", "kind", E.FollowUpKind),
        enum_check("follow_ups", "status", E.FollowUpStatus),
        Index("ix_follow_ups_status_next_run_at", "status", "next_run_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = _fk("cases.id")
    target_user_id: Mapped[uuid.UUID] = _fk("users.id")
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    status: Mapped[str] = mapped_column(Text, server_default=text("'scheduled'"), nullable=False)
    created_at: Mapped[datetime] = _created()


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        _in_check("channel", ["in_app", "email"], "ck_notifications_channel"),
        Index("ix_notifications_user_id_read_at", "user_id", "read_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    case_id: Mapped[uuid.UUID | None] = _fk("cases.id", nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    channel: Mapped[str] = mapped_column(Text, server_default=text("'in_app'"), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- knowledge
KNOWLEDGE_TSV_EXPR = "to_tsvector('english', coalesce(title, '') || ' ' || coalesce(content, ''))"


class KnowledgeItem(Base):
    __tablename__ = "knowledge_items"
    __table_args__ = (
        enum_check("knowledge_items", "kind", E.KnowledgeKind),
        Index(
            "ix_knowledge_items_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_knowledge_items_tsv", "tsv", postgresql_using="gin"),
        Index("ix_knowledge_items_kind", "kind"),
        Index("ix_knowledge_items_source", "source"),
    )

    id: Mapped[uuid.UUID] = _pk()
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    authority: Mapped[int] = mapped_column(Integer, nullable=False)
    owner: Mapped[str | None] = mapped_column(Text)
    effective_from: Mapped[date] = mapped_column(Date, server_default=func.current_date(), nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    last_verified_at: Mapped[date] = mapped_column(Date, server_default=func.current_date(), nullable=False)
    review_due_at: Mapped[date | None] = mapped_column(Date)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    tsv: Mapped[str | None] = mapped_column(TSVECTOR, Computed(KNOWLEDGE_TSV_EXPR, persisted=True))
    meta: Mapped[dict] = _jsonb()
    created_at: Mapped[datetime] = _created()


class BusinessRule(Base):
    __tablename__ = "business_rules"
    __table_args__ = (enum_check("business_rules", "owner_role", E.Role), Index("ix_business_rules_domain", "domain"))

    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[dict] = _jsonb()
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"), nullable=False)
    owner_role: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (enum_check("feedback", "verdict", E.FeedbackVerdict),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID | None] = _fk("cases.id", nullable=True)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    correction: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- audit & observability
class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        enum_check("audit_events", "actor_type", E.AuthorType),
        Index("ix_audit_events_case_id", "case_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    case_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = _jsonb()
    prev_hash: Mapped[str] = mapped_column(Text, nullable=False)
    hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)


class LlmCall(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (
        _in_check("status", ["ok", "error"], "ck_llm_calls_status"),
        Index("ix_llm_calls_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID | None] = _fk("cases.id", nullable=True)
    job_id: Mapped[uuid.UUID | None] = _fk("jobs.id", nullable=True)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    effort: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), server_default=text("0"), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        enum_check("tool_calls", "tier", E.ToolTier),
        enum_check("tool_calls", "status", E.ToolCallStatus),
        Index("ix_tool_calls_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID | None] = _fk("cases.id", nullable=True)
    job_id: Mapped[uuid.UUID | None] = _fk("jobs.id", nullable=True)
    tool_name: Mapped[str] = mapped_column(Text, nullable=False)
    tier: Mapped[str] = mapped_column(Text, nullable=False)
    input: Mapped[dict] = _jsonb()
    output_summary: Mapped[str | None] = mapped_column(Text)
    output: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    approval_id: Mapped[uuid.UUID | None] = _fk("approvals.id", nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    created_at: Mapped[datetime] = _created()


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        enum_check("jobs", "status", E.JobStatus),
        Index("ix_jobs_status_run_at", "status", "run_at"),
        Index("ix_jobs_case_id", "case_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    type: Mapped[str] = mapped_column(Text, nullable=False)
    case_id: Mapped[uuid.UUID | None] = _fk("cases.id", nullable=True)
    payload: Mapped[dict] = _jsonb()
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"), nullable=False)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, server_default=text("5"), nullable=False)
    locked_by: Mapped[str | None] = mapped_column(Text)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checkpoint: Mapped[dict | None] = mapped_column(JSONB)
    last_error: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
