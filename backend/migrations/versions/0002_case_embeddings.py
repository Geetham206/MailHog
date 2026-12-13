"""case_embeddings (Session 2, additive)

Revision ID: 0002_case_embeddings
Revises: 0001_initial
"""

from __future__ import annotations

from alembic import op

revision = "0002_case_embeddings"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS case_embeddings (
            case_id uuid PRIMARY KEY REFERENCES cases(id) ON DELETE RESTRICT,
            embedding vector(384) NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_case_embeddings_embedding_hnsw "
        "ON case_embeddings USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS case_embeddings")
