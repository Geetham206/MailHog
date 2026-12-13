"""Case embeddings for duplicate detection (additive table `case_embeddings`, migration 0002)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, func, select
from sqlalchemy.dialects.postgresql import UUID, insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from resolve.core.models import EMBEDDING_DIM, Base, Case, Fact
from resolve.knowledge.embed import embed


class CaseEmbedding(Base):
    __tablename__ = "case_embeddings"

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="RESTRICT"), primary_key=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def case_text(db: Session, case: Case) -> str:
    facts = db.execute(
        select(Fact.key, Fact.value).where(Fact.case_id == case.id, Fact.superseded_by_id.is_(None)).limit(20)
    ).all()
    fact_text = "; ".join(f"{k}: {v}" for k, v in facts)
    return f"{case.title}\n{case.summary or ''}\n{fact_text}"[:4000]


def upsert_case_embedding(db: Session, case: Case, text: str | None = None) -> list[float]:
    vec = embed([text or case_text(db, case)])[0]
    stmt = insert(CaseEmbedding).values(case_id=case.id, embedding=vec)
    stmt = stmt.on_conflict_do_update(index_elements=["case_id"], set_={"embedding": vec, "updated_at": func.now()})
    db.execute(stmt)
    return vec
