"""SQLAlchemy models. Portable: runs on Postgres (runtime) and SQLite (tests).

Timestamps are stored in UTC. On SQLite they come back naive (UTC wall time).
`customers.region` is the collections team the customer's account is allocated to.
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Time,
)
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Team(Base):
    __tablename__ = "teams"
    id = Column(Integer, primary_key=True)
    name = Column(String(64), unique=True, nullable=False)


class Agent(Base):
    __tablename__ = "agents"
    id = Column(Integer, primary_key=True)
    name = Column(String(128), nullable=False)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)


class Customer(Base):
    __tablename__ = "customers"
    id = Column(Integer, primary_key=True)
    name = Column(String(128), nullable=False)
    phone = Column(String(32), nullable=False)
    region = Column(String(64), nullable=False)
    timezone = Column(String(64), nullable=False, default="Asia/Kolkata")


class Account(Base):
    __tablename__ = "accounts"
    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False)
    outstanding = Column(Numeric(14, 2), nullable=False, default=0)


class Payment(Base):
    __tablename__ = "payments"
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False, index=True)
    amount = Column(Numeric(12, 2), nullable=False)
    status = Column(String(16), nullable=False)  # SUCCESS | REVERSED | PENDING
    channel = Column(String(32), nullable=False)
    gateway_ref = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, index=True)


class CallingPolicy(Base):
    __tablename__ = "calling_policy"
    __table_args__ = (PrimaryKeyConstraint("team_id", "env"),)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    window_start = Column(Time, nullable=False)
    window_end = Column(Time, nullable=False)
    basis = Column(String(32), nullable=False, default="customer_local")
    env = Column(String(16), nullable=False, default="staging")


class CallAttempt(Base):
    __tablename__ = "call_attempts"
    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False)
    attempted_at = Column(DateTime(timezone=True), nullable=False, index=True)
    outcome = Column(String(16), nullable=False)  # CONNECTED | NO_ANSWER | BLOCKED_POLICY
    block_reason = Column(String(64))


class WaTemplate(Base):
    __tablename__ = "wa_templates"
    name = Column(String(64), primary_key=True)
    status = Column(String(16), nullable=False)  # APPROVED | REJECTED | PENDING
    rejection_reason = Column(String(256))


class WaMessage(Base):
    __tablename__ = "wa_messages"
    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False)
    template = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False)  # SENT | DELIVERED | FAILED
    error_code = Column(String(64))
    created_at = Column(DateTime(timezone=True), nullable=False, index=True)


class AgentActivity(Base):
    __tablename__ = "agent_activity"
    __table_args__ = (PrimaryKeyConstraint("agent_id", "day"),)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False)
    day = Column(Date, nullable=False)
    talk_secs = Column(Integer, nullable=False, default=0)
    acw_secs = Column(Integer, nullable=False, default=0)
    idle_secs = Column(Integer, nullable=False, default=0)
    calls = Column(Integer, nullable=False, default=0)
    connects = Column(Integer, nullable=False, default=0)
    ptp_count = Column(Integer, nullable=False, default=0)


class AppConfig(Base):
    __tablename__ = "app_config"
    __table_args__ = (PrimaryKeyConstraint("key", "scope", "env"),)
    key = Column(String(128), nullable=False)
    scope = Column(String(64), nullable=False, default="global")
    value = Column(JSON, nullable=False)
    env = Column(String(16), nullable=False, default="staging")
