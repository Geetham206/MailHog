"""ownership: recurrence_signals, prd_comments, ticket key sequence, sweep indexes (Session 3, additive)

Revision ID: 0003_ownership
Revises: 0002_case_embeddings
"""

from __future__ import annotations

from alembic import op

revision = "0003_ownership"
down_revision = "0002_case_embeddings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS recurrence_signals (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            cluster_key text NOT NULL,
            case_ids uuid[] NOT NULL DEFAULT '{}'::uuid[],
            first_seen timestamptz NOT NULL,
            last_seen timestamptz NOT NULL,
            count integer NOT NULL DEFAULT 0,
            problem_case_id uuid NULL REFERENCES cases(id) ON DELETE RESTRICT,
            status text NOT NULL DEFAULT 'open',
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_recurrence_signals_status CHECK (status IN ('open', 'raised', 'dismissed')),
            CONSTRAINT uq_recurrence_signals_cluster_key UNIQUE (cluster_key)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_recurrence_signals_status ON recurrence_signals (status)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS prd_comments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            prd_id uuid NOT NULL REFERENCES prds(id) ON DELETE RESTRICT,
            version integer NOT NULL,
            section text NOT NULL,
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            body text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_prd_comments_prd_id_version ON prd_comments (prd_id, version)")

    # Ticket keys RES-{n} come from this sequence (BuiltinTracker).
    op.execute("CREATE SEQUENCE IF NOT EXISTS ticket_key_seq START 1")

    # Indexes used by the scheduler sweeps and the PRD/ticket lookups.
    op.execute("CREATE INDEX IF NOT EXISTS ix_tickets_case_id_status ON tickets (case_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tickets_status_updated_at ON tickets (status, updated_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tickets_prd_id ON tickets (prd_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_approvals_status_due_at ON approvals (status, due_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_decisions_prd_id_status ON decisions (prd_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_follow_ups_case_id ON follow_ups (case_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_feedback_target ON feedback (target_type, verdict)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_knowledge_items_review_due_at ON knowledge_items (review_due_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_validations_case_id_created_at ON validations (case_id, created_at)")


def downgrade() -> None:
    for ix in ("ix_validations_case_id_created_at", "ix_knowledge_items_review_due_at", "ix_feedback_target",
               "ix_follow_ups_case_id", "ix_decisions_prd_id_status", "ix_approvals_status_due_at",
               "ix_tickets_prd_id", "ix_tickets_status_updated_at", "ix_tickets_case_id_status"):
        op.execute(f"DROP INDEX IF EXISTS {ix}")
    op.execute("DROP SEQUENCE IF EXISTS ticket_key_seq")
    op.execute("DROP TABLE IF EXISTS prd_comments")
    op.execute("DROP TABLE IF EXISTS recurrence_signals")
