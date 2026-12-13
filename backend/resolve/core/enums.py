"""Enumerations (CONTRACTS §3). Stored as text columns with CHECK constraints."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    requester = "requester"
    ops_manager = "ops_manager"
    product_manager = "product_manager"
    engineer = "engineer"
    eng_lead = "eng_lead"
    compliance_officer = "compliance_officer"
    admin = "admin"


class CaseStatus(StrEnum):
    new = "new"
    gathering = "gathering"
    triaged = "triaged"
    investigating = "investigating"
    fixing = "fixing"
    awaiting_approval = "awaiting_approval"
    prd_drafting = "prd_drafting"
    prd_review = "prd_review"
    in_delivery = "in_delivery"
    waiting_on_requester = "waiting_on_requester"
    escalated = "escalated"
    validating = "validating"
    resolved = "resolved"
    reopened = "reopened"
    closed = "closed"


class CaseType(StrEnum):
    undetermined = "undetermined"
    bug = "bug"
    feature = "feature"
    enhancement = "enhancement"
    config_ops = "config_ops"
    duplicate = "duplicate"


class AuthorType(StrEnum):
    user = "user"
    agent = "agent"
    system = "system"


class FactSource(StrEnum):
    user = "user"
    tool = "tool"
    knowledge = "knowledge"
    agent_inference = "agent_inference"


class QuestionStatus(StrEnum):
    open = "open"
    answered = "answered"
    dropped = "dropped"


class AssumptionStatus(StrEnum):
    unverified = "unverified"
    confirmed = "confirmed"
    rejected = "rejected"


class HypothesisStatus(StrEnum):
    open = "open"
    supported = "supported"
    refuted = "refuted"


class EvidenceKind(StrEnum):
    logs = "logs"
    sql = "sql"
    api = "api"
    code = "code"
    test = "test"
    knowledge = "knowledge"
    user = "user"
    config = "config"


class FixResult(StrEnum):
    passed = "passed"
    failed = "failed"
    error = "error"


class PrdStatus(StrEnum):
    draft = "draft"
    in_review = "in_review"
    approved = "approved"
    superseded = "superseded"


class DecisionStatus(StrEnum):
    proposed = "proposed"
    agreed = "agreed"
    contested = "contested"
    superseded = "superseded"


class ConflictStatus(StrEnum):
    open = "open"
    resolved = "resolved"


class ApprovalSubject(StrEnum):
    prd_version = "prd_version"
    config_change = "config_change"
    decision = "decision"
    fix_pr = "fix_pr"
    escalation = "escalation"
    conflict_resolution = "conflict_resolution"
    classification_override = "classification_override"
    runbook_action = "runbook_action"


class ApprovalStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    expired = "expired"
    cancelled = "cancelled"


class TicketKind(StrEnum):
    epic = "epic"
    story = "story"
    task = "task"
    bug = "bug"


class TicketStatus(StrEnum):
    todo = "todo"
    in_progress = "in_progress"
    in_review = "in_review"
    blocked = "blocked"
    done = "done"
    wont_do = "wont_do"


class FollowUpKind(StrEnum):
    info_request = "info_request"
    approval_reminder = "approval_reminder"
    stale_ticket = "stale_ticket"
    progress_update = "progress_update"
    validation_check = "validation_check"


class FollowUpStatus(StrEnum):
    scheduled = "scheduled"
    done = "done"
    cancelled = "cancelled"


class ValidationKind(StrEnum):
    repro_rerun = "repro_rerun"
    metric_check = "metric_check"
    requester_confirmation = "requester_confirmation"


class ValidationResult(StrEnum):
    pending = "pending"
    passed = "pass"
    fail = "fail"


class KnowledgeKind(StrEnum):
    resolved_bug = "resolved_bug"
    doc = "doc"
    prd = "prd"
    business_rule = "business_rule"
    runbook = "runbook"
    feedback = "feedback"


class FeedbackVerdict(StrEnum):
    up = "up"
    down = "down"
    correction = "correction"


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    dead = "dead"


class ToolTier(StrEnum):
    read = "read"
    case_write = "case_write"
    sandbox_write = "sandbox_write"
    repo_write = "repo_write"
    ticket_write = "ticket_write"
    notify = "notify"
    approval_required = "approval_required"
    forbidden = "forbidden"


class ToolCallStatus(StrEnum):
    ok = "ok"
    error = "error"
    denied = "denied"
    needs_approval = "needs_approval"


class Env(StrEnum):
    sandbox = "sandbox"
    staging = "staging"
    production = "production"


def values(enum_cls: type[StrEnum]) -> list[str]:
    """All string values of an enum (used for CHECK constraints)."""
    return [m.value for m in enum_cls]
