"""ORM classes for the Session 3 additive tables (migration 0003_ownership, CONTRACTS §4 planned tables).

They share the declarative `Base` of `resolve.core.models` so relationships/metadata stay in one place.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from resolve.core.models import Base

RECURRENCE_STATUSES = ("open", "raised", "dismissed")


class RecurrenceSignal(Base):
    __tablename__ = "recurrence_signals"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'raised', 'dismissed')", name="ck_recurrence_signals_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                          server_default=text("gen_random_uuid()"))
    cluster_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    case_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)),
                                                      server_default=text("'{}'::uuid[]"), nullable=False)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    count: Mapped[int] = mapped_column(Integer, server_default=text("0"), nullable=False)
    problem_case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PrdComment(Base):
    __tablename__ = "prd_comments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                          server_default=text("gen_random_uuid()"))
    prd_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("prds.id", ondelete="RESTRICT"),
                                              nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    section: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"),
                                               nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
