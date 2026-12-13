"""initial schema: every table in CONTRACTS §4, plus the audit append-only trigger.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-13

The DDL below is a frozen snapshot rendered from resolve/core/models.py at the time of
this revision (PostgreSQL dialect). Later sessions add their own revisions; never edit this one.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATEMENTS = [
    """
﻿CREATE SEQUENCE cases_number_seq
    """,
    """
CREATE TABLE audit_events (
    id BIGSERIAL NOT NULL,
    ts TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    actor_type TEXT NOT NULL,
    actor_id UUID,
    case_id UUID,
    action TEXT NOT NULL,
    payload JSONB DEFAULT '{}'::jsonb NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_audit_events_actor_type CHECK (actor_type IN ('user', 'agent', 'system')),
    UNIQUE (hash)
)
    """,
    """
CREATE INDEX ix_audit_events_case_id ON audit_events (case_id)
    """,
    """
CREATE TABLE business_rules (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    statement TEXT NOT NULL,
    domain TEXT NOT NULL,
    params JSONB DEFAULT '{}'::jsonb NOT NULL,
    tags TEXT[] DEFAULT '{}'::text[] NOT NULL,
    owner_role TEXT NOT NULL,
    version INTEGER DEFAULT 1 NOT NULL,
    effective_from DATE NOT NULL,
    effective_to DATE,
    PRIMARY KEY (id),
    CONSTRAINT ck_business_rules_owner_role CHECK (owner_role IN ('requester', 'ops_manager', 'product_manager', 'engineer', 'eng_lead', 'compliance_officer', 'admin')),
    UNIQUE (code)
)
    """,
    """
CREATE INDEX ix_business_rules_domain ON business_rules (domain)
    """,
    """
CREATE TABLE knowledge_items (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    authority INTEGER NOT NULL,
    owner TEXT,
    effective_from DATE DEFAULT CURRENT_DATE NOT NULL,
    effective_to DATE,
    last_verified_at DATE DEFAULT CURRENT_DATE NOT NULL,
    review_due_at DATE,
    embedding VECTOR(384),
    tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', coalesce(title, '') || ' ' || coalesce(content, ''))) STORED,
    meta JSONB DEFAULT '{}'::jsonb NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_knowledge_items_kind CHECK (kind IN ('resolved_bug', 'doc', 'prd', 'business_rule', 'runbook', 'feedback'))
)
    """,
    """
CREATE INDEX ix_knowledge_items_embedding_hnsw ON knowledge_items USING hnsw (embedding vector_cosine_ops)
    """,
    """
CREATE INDEX ix_knowledge_items_kind ON knowledge_items (kind)
    """,
    """
CREATE INDEX ix_knowledge_items_source ON knowledge_items (source)
    """,
    """
CREATE INDEX ix_knowledge_items_tsv ON knowledge_items USING gin (tsv)
    """,
    """
CREATE TABLE users (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    email TEXT NOT NULL,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    team TEXT,
    is_active BOOLEAN DEFAULT true NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_users_role CHECK (role IN ('requester', 'ops_manager', 'product_manager', 'engineer', 'eng_lead', 'compliance_officer', 'admin')),
    UNIQUE (email)
)
    """,
    """
CREATE TABLE cases (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    number INTEGER DEFAULT nextval('cases_number_seq') NOT NULL,
    title TEXT NOT NULL,
    requester_id UUID NOT NULL,
    owner_id UUID,
    status TEXT DEFAULT 'new' NOT NULL,
    type TEXT DEFAULT 'undetermined' NOT NULL,
    priority TEXT,
    severity TEXT,
    summary TEXT,
    sufficiency_score FLOAT,
    duplicate_of_id UUID,
    tokens_used INTEGER DEFAULT 0 NOT NULL,
    cost_usd NUMERIC(10, 4) DEFAULT 0 NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    closed_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT ck_cases_status CHECK (status IN ('new', 'gathering', 'triaged', 'investigating', 'fixing', 'awaiting_approval', 'prd_drafting', 'prd_review', 'in_delivery', 'waiting_on_requester', 'escalated', 'validating', 'resolved', 'reopened', 'closed')),
    CONSTRAINT ck_cases_type CHECK (type IN ('undetermined', 'bug', 'feature', 'enhancement', 'config_ops', 'duplicate')),
    CONSTRAINT ck_cases_priority CHECK (priority IN ('P1', 'P2', 'P3', 'P4')),
    UNIQUE (number),
    FOREIGN KEY(requester_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(duplicate_of_id) REFERENCES cases (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_cases_requester_id ON cases (requester_id)
    """,
    """
CREATE INDEX ix_cases_status ON cases (status)
    """,
    """
CREATE TABLE approvals (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    group_id UUID NOT NULL,
    case_id UUID NOT NULL,
    subject_type TEXT NOT NULL,
    subject_id UUID,
    payload JSONB DEFAULT '{}'::jsonb NOT NULL,
    required_role TEXT NOT NULL,
    approver_id UUID,
    status TEXT DEFAULT 'pending' NOT NULL,
    comment TEXT,
    due_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    decided_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT ck_approvals_subject_type CHECK (subject_type IN ('prd_version', 'config_change', 'decision', 'fix_pr', 'escalation', 'conflict_resolution', 'classification_override', 'runbook_action')),
    CONSTRAINT ck_approvals_required_role CHECK (required_role IN ('requester', 'ops_manager', 'product_manager', 'engineer', 'eng_lead', 'compliance_officer', 'admin')),
    CONSTRAINT ck_approvals_status CHECK (status IN ('pending', 'approved', 'rejected', 'expired', 'cancelled')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(approver_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_approvals_case_id ON approvals (case_id)
    """,
    """
CREATE INDEX ix_approvals_group_id ON approvals (group_id)
    """,
    """
CREATE INDEX ix_approvals_status_required_role ON approvals (status, required_role)
    """,
    """
CREATE TABLE case_watchers (
    case_id UUID NOT NULL,
    user_id UUID NOT NULL,
    CONSTRAINT pk_case_watchers PRIMARY KEY (case_id, user_id),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE TABLE classifications (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    version INTEGER NOT NULL,
    label TEXT NOT NULL,
    confidence FLOAT NOT NULL,
    rationale TEXT NOT NULL,
    evidence_ids UUID[] DEFAULT '{}'::uuid[] NOT NULL,
    alternatives JSONB DEFAULT '[]'::jsonb NOT NULL,
    created_by TEXT NOT NULL,
    created_by_user_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_classifications_label CHECK (label IN ('bug', 'feature', 'enhancement', 'config_ops', 'duplicate')),
    CONSTRAINT ck_classifications_created_by CHECK (created_by IN ('agent', 'user')),
    CONSTRAINT uq_classifications_case_id_version UNIQUE (case_id, version),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE TABLE escalations (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    to_role TEXT NOT NULL,
    to_user_id UUID,
    report JSONB DEFAULT '{}'::jsonb NOT NULL,
    report_markdown TEXT DEFAULT '' NOT NULL,
    status TEXT DEFAULT 'open' NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_escalations_to_role CHECK (to_role IN ('requester', 'ops_manager', 'product_manager', 'engineer', 'eng_lead', 'compliance_officer', 'admin')),
    CONSTRAINT ck_escalations_status CHECK (status IN ('open', 'acknowledged', 'resolved')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(to_user_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_escalations_case_id ON escalations (case_id)
    """,
    """
CREATE TABLE feedback (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID,
    target_type TEXT NOT NULL,
    target_id UUID,
    verdict TEXT NOT NULL,
    correction TEXT,
    user_id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_feedback_verdict CHECK (verdict IN ('up', 'down', 'correction')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE TABLE fix_attempts (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    attempt_no INTEGER NOT NULL,
    branch TEXT NOT NULL,
    hypothesis_ids UUID[] DEFAULT '{}'::uuid[] NOT NULL,
    diff TEXT,
    test_command TEXT,
    test_output TEXT,
    result TEXT NOT NULL,
    failure_analysis TEXT,
    refuted_assumption TEXT,
    pr_url TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_fix_attempts_result CHECK (result IN ('passed', 'failed', 'error')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_fix_attempts_case_id ON fix_attempts (case_id)
    """,
    """
CREATE TABLE follow_ups (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    target_user_id UUID NOT NULL,
    kind TEXT NOT NULL,
    reason TEXT NOT NULL,
    next_run_at TIMESTAMP WITH TIME ZONE NOT NULL,
    attempts INTEGER DEFAULT 0 NOT NULL,
    status TEXT DEFAULT 'scheduled' NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_follow_ups_kind CHECK (kind IN ('info_request', 'approval_reminder', 'stale_ticket', 'progress_update', 'validation_check')),
    CONSTRAINT ck_follow_ups_status CHECK (status IN ('scheduled', 'done', 'cancelled')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(target_user_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_follow_ups_status_next_run_at ON follow_ups (status, next_run_at)
    """,
    """
CREATE TABLE hypotheses (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    statement TEXT NOT NULL,
    status TEXT DEFAULT 'open' NOT NULL,
    confidence FLOAT DEFAULT 0.5 NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_hypotheses_status CHECK (status IN ('open', 'supported', 'refuted')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_hypotheses_case_id ON hypotheses (case_id)
    """,
    """
CREATE TABLE jobs (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    type TEXT NOT NULL,
    case_id UUID,
    payload JSONB DEFAULT '{}'::jsonb NOT NULL,
    status TEXT DEFAULT 'queued' NOT NULL,
    run_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    attempts INTEGER DEFAULT 0 NOT NULL,
    max_attempts INTEGER DEFAULT 5 NOT NULL,
    locked_by TEXT,
    locked_until TIMESTAMP WITH TIME ZONE,
    checkpoint JSONB,
    last_error TEXT,
    idempotency_key TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_jobs_status CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'dead')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    UNIQUE (idempotency_key)
)
    """,
    """
CREATE INDEX ix_jobs_case_id ON jobs (case_id)
    """,
    """
CREATE INDEX ix_jobs_status_run_at ON jobs (status, run_at)
    """,
    """
CREATE TABLE messages (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    author_type TEXT NOT NULL,
    author_id UUID,
    body TEXT NOT NULL,
    meta JSONB DEFAULT '{}'::jsonb NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_messages_author_type CHECK (author_type IN ('user', 'agent', 'system')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(author_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_messages_case_id_created_at ON messages (case_id, created_at)
    """,
    """
CREATE TABLE notifications (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    user_id UUID NOT NULL,
    case_id UUID,
    title TEXT NOT NULL,
    body TEXT DEFAULT '' NOT NULL,
    channel TEXT DEFAULT 'in_app' NOT NULL,
    read_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_notifications_channel CHECK (channel IN ('in_app', 'email')),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_notifications_user_id_read_at ON notifications (user_id, read_at)
    """,
    """
CREATE TABLE prds (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    title TEXT NOT NULL,
    current_version INTEGER DEFAULT 1 NOT NULL,
    approved_version INTEGER,
    status TEXT DEFAULT 'draft' NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_prds_status CHECK (status IN ('draft', 'in_review', 'approved', 'superseded')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_prds_case_id ON prds (case_id)
    """,
    """
CREATE TABLE validations (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    kind TEXT NOT NULL,
    result TEXT DEFAULT 'pending' NOT NULL,
    details JSONB DEFAULT '{}'::jsonb NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_validations_kind CHECK (kind IN ('repro_rerun', 'metric_check', 'requester_confirmation')),
    CONSTRAINT ck_validations_result CHECK (result IN ('pending', 'pass', 'fail')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_validations_case_id ON validations (case_id)
    """,
    """
CREATE TABLE decisions (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    prd_id UUID NOT NULL,
    code TEXT NOT NULL,
    section TEXT,
    statement TEXT NOT NULL,
    status TEXT DEFAULT 'proposed' NOT NULL,
    proposed_by_user_id UUID,
    agreed_by UUID[] DEFAULT '{}'::uuid[] NOT NULL,
    agreed_at TIMESTAMP WITH TIME ZONE,
    approval_id UUID,
    supersedes_id UUID,
    superseded_by_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_decisions_status CHECK (status IN ('proposed', 'agreed', 'contested', 'superseded')),
    CONSTRAINT uq_decisions_prd_id_code UNIQUE (prd_id, code),
    FOREIGN KEY(prd_id) REFERENCES prds (id) ON DELETE RESTRICT,
    FOREIGN KEY(proposed_by_user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(approval_id) REFERENCES approvals (id) ON DELETE RESTRICT,
    FOREIGN KEY(supersedes_id) REFERENCES decisions (id) ON DELETE RESTRICT,
    FOREIGN KEY(superseded_by_id) REFERENCES decisions (id) ON DELETE RESTRICT
)
    """,
    """
CREATE TABLE llm_calls (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID,
    job_id UUID,
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    effort TEXT,
    input_tokens INTEGER DEFAULT 0 NOT NULL,
    output_tokens INTEGER DEFAULT 0 NOT NULL,
    cache_read_tokens INTEGER DEFAULT 0 NOT NULL,
    cache_write_tokens INTEGER DEFAULT 0 NOT NULL,
    cost_usd NUMERIC(10, 6) DEFAULT 0 NOT NULL,
    latency_ms INTEGER DEFAULT 0 NOT NULL,
    stop_reason TEXT,
    status TEXT NOT NULL,
    error TEXT,
    trace_id TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_llm_calls_status CHECK (status IN ('ok', 'error')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(job_id) REFERENCES jobs (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_llm_calls_case_id ON llm_calls (case_id)
    """,
    """
CREATE TABLE prd_versions (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    prd_id UUID NOT NULL,
    version INTEGER NOT NULL,
    content JSONB DEFAULT '{}'::jsonb NOT NULL,
    markdown TEXT DEFAULT '' NOT NULL,
    change_reason TEXT,
    author_type TEXT NOT NULL,
    author_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_prd_versions_author_type CHECK (author_type IN ('user', 'agent', 'system')),
    CONSTRAINT uq_prd_versions_prd_id_version UNIQUE (prd_id, version),
    FOREIGN KEY(prd_id) REFERENCES prds (id) ON DELETE RESTRICT,
    FOREIGN KEY(author_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE TABLE tickets (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    prd_id UUID,
    key TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT DEFAULT '' NOT NULL,
    acceptance_criteria JSONB DEFAULT '[]'::jsonb NOT NULL,
    status TEXT DEFAULT 'todo' NOT NULL,
    assignee_id UUID,
    parent_id UUID,
    prd_section TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_tickets_kind CHECK (kind IN ('epic', 'story', 'task', 'bug')),
    CONSTRAINT ck_tickets_status CHECK (status IN ('todo', 'in_progress', 'in_review', 'blocked', 'done', 'wont_do')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(prd_id) REFERENCES prds (id) ON DELETE RESTRICT,
    UNIQUE (key),
    FOREIGN KEY(assignee_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(parent_id) REFERENCES tickets (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_tickets_case_id ON tickets (case_id)
    """,
    """
CREATE TABLE tool_calls (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID,
    job_id UUID,
    tool_name TEXT NOT NULL,
    tier TEXT NOT NULL,
    input JSONB DEFAULT '{}'::jsonb NOT NULL,
    output_summary TEXT,
    output JSONB,
    status TEXT NOT NULL,
    approval_id UUID,
    latency_ms INTEGER DEFAULT 0 NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_tool_calls_tier CHECK (tier IN ('read', 'case_write', 'sandbox_write', 'repo_write', 'ticket_write', 'notify', 'approval_required', 'forbidden')),
    CONSTRAINT ck_tool_calls_status CHECK (status IN ('ok', 'error', 'denied', 'needs_approval')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(job_id) REFERENCES jobs (id) ON DELETE RESTRICT,
    FOREIGN KEY(approval_id) REFERENCES approvals (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_tool_calls_case_id ON tool_calls (case_id)
    """,
    """
CREATE TABLE conflicts (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    prd_id UUID NOT NULL,
    decision_id UUID NOT NULL,
    conflicting_statement TEXT NOT NULL,
    raised_by_user_id UUID NOT NULL,
    parties UUID[] DEFAULT '{}'::uuid[] NOT NULL,
    evidence JSONB DEFAULT '[]'::jsonb NOT NULL,
    options JSONB DEFAULT '[]'::jsonb NOT NULL,
    status TEXT DEFAULT 'open' NOT NULL,
    resolution TEXT,
    resolution_decision_id UUID,
    resolved_by_user_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    resolved_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT ck_conflicts_status CHECK (status IN ('open', 'resolved')),
    FOREIGN KEY(prd_id) REFERENCES prds (id) ON DELETE RESTRICT,
    FOREIGN KEY(decision_id) REFERENCES decisions (id) ON DELETE RESTRICT,
    FOREIGN KEY(raised_by_user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(resolution_decision_id) REFERENCES decisions (id) ON DELETE RESTRICT,
    FOREIGN KEY(resolved_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_conflicts_prd_id ON conflicts (prd_id)
    """,
    """
CREATE TABLE evidence (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    hypothesis_id UUID,
    kind TEXT NOT NULL,
    summary TEXT NOT NULL,
    payload JSONB DEFAULT '{}'::jsonb NOT NULL,
    tool_call_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_evidence_kind CHECK (kind IN ('logs', 'sql', 'api', 'code', 'test', 'knowledge', 'user', 'config')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(hypothesis_id) REFERENCES hypotheses (id) ON DELETE RESTRICT,
    FOREIGN KEY(tool_call_id) REFERENCES tool_calls (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_evidence_case_id ON evidence (case_id)
    """,
    """
CREATE TABLE ticket_links (
    from_ticket_id UUID NOT NULL,
    to_ticket_id UUID NOT NULL,
    kind TEXT NOT NULL,
    CONSTRAINT pk_ticket_links PRIMARY KEY (from_ticket_id, to_ticket_id, kind),
    CONSTRAINT ck_ticket_links_kind CHECK (kind IN ('blocks', 'depends_on', 'relates')),
    FOREIGN KEY(from_ticket_id) REFERENCES tickets (id) ON DELETE RESTRICT,
    FOREIGN KEY(to_ticket_id) REFERENCES tickets (id) ON DELETE RESTRICT
)
    """,
    """
CREATE TABLE assumptions (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    statement TEXT NOT NULL,
    status TEXT DEFAULT 'unverified' NOT NULL,
    evidence_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_assumptions_status CHECK (status IN ('unverified', 'confirmed', 'rejected')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(evidence_id) REFERENCES evidence (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_assumptions_case_id ON assumptions (case_id)
    """,
    """
CREATE TABLE facts (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT NOT NULL,
    evidence_id UUID,
    confidence FLOAT DEFAULT 1.0 NOT NULL,
    superseded_by_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_facts_source CHECK (source IN ('user', 'tool', 'knowledge', 'agent_inference')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(evidence_id) REFERENCES evidence (id) ON DELETE RESTRICT,
    FOREIGN KEY(superseded_by_id) REFERENCES facts (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_facts_case_id ON facts (case_id)
    """,
    """
CREATE TABLE open_questions (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    case_id UUID NOT NULL,
    question TEXT NOT NULL,
    why TEXT,
    blocking BOOLEAN DEFAULT false NOT NULL,
    asked_to_user_id UUID,
    status TEXT DEFAULT 'open' NOT NULL,
    answer_fact_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    resolved_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT ck_open_questions_status CHECK (status IN ('open', 'answered', 'dropped')),
    FOREIGN KEY(case_id) REFERENCES cases (id) ON DELETE RESTRICT,
    FOREIGN KEY(asked_to_user_id) REFERENCES users (id) ON DELETE RESTRICT,
    FOREIGN KEY(answer_fact_id) REFERENCES facts (id) ON DELETE RESTRICT
)
    """,
    """
CREATE INDEX ix_open_questions_case_id ON open_questions (case_id)
    """,
]

POST_STATEMENTS = [
    "ALTER SEQUENCE cases_number_seq OWNED BY cases.number",
    # audit_events is append-only by construction: block UPDATE and DELETE (and TRUNCATE).
    """
    CREATE OR REPLACE FUNCTION audit_events_block_mutation() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'audit_events is append-only (% blocked)', TG_OP
            USING ERRCODE = 'insufficient_privilege';
    END;
    $$
    """,
    """
    CREATE TRIGGER trg_audit_events_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_events_block_mutation()
    """,
    """
    CREATE TRIGGER trg_audit_events_no_truncate
    BEFORE TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION audit_events_block_mutation()
    """,
]

DROP_ORDER = [
    "open_questions",
    "facts",
    "assumptions",
    "ticket_links",
    "evidence",
    "conflicts",
    "tool_calls",
    "tickets",
    "prd_versions",
    "llm_calls",
    "decisions",
    "validations",
    "prds",
    "notifications",
    "messages",
    "jobs",
    "hypotheses",
    "follow_ups",
    "fix_attempts",
    "feedback",
    "escalations",
    "classifications",
    "case_watchers",
    "approvals",
    "cases",
    "users",
    "knowledge_items",
    "business_rules",
    "audit_events",
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    for stmt in STATEMENTS:
        op.execute(stmt)
    for stmt in POST_STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON audit_events")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_no_update_delete ON audit_events")
    for table in DROP_ORDER:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("DROP FUNCTION IF EXISTS audit_events_block_mutation()")
    op.execute("DROP SEQUENCE IF EXISTS cases_number_seq")
