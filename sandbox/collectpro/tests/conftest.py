"""Fixtures: an in-memory SQLite database with a tiny, hand-built world.

SQLite stores timestamps as naive UTC wall time, so always insert UTC datetimes (see `utc`).
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from collectpro.models import Account, Agent, AppConfig, Base, CallingPolicy, Customer, Team, WaTemplate

IST = ZoneInfo("Asia/Kolkata")


def utc(y: int, m: int, d: int, hh: int = 0, mm: int = 0, tz: ZoneInfo = IST) -> datetime:
    """Build a local wall-clock time in `tz` and return it as an aware UTC datetime."""
    return datetime(y, m, d, hh, mm, tzinfo=tz).astimezone(UTC)


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, future=True, expire_on_commit=False)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


@pytest.fixture
def world(session):
    session.add_all([Team(id=1, name="North"), Team(id=2, name="West-2")])
    session.add_all([Agent(id=1, name="Asha North", team_id=1), Agent(id=2, name="Bilal West", team_id=2)])
    session.add_all([
        Customer(id=1, name="Customer One", phone="+919800000001", region="North", timezone="Asia/Kolkata"),
        Customer(id=2, name="Customer Two", phone="+919800000002", region="West-2", timezone="Asia/Kolkata"),
        Customer(id=3, name="Customer Three", phone="+971500000003", region="North", timezone="Asia/Dubai"),
    ])
    session.add_all([
        Account(id=1, customer_id=1, outstanding=100000),
        Account(id=2, customer_id=2, outstanding=50000),
        Account(id=3, customer_id=3, outstanding=50000),
    ])
    for team_id in (1, 2):
        session.add(CallingPolicy(team_id=team_id, window_start=time(8, 0), window_end=time(19, 0),
                                  basis="customer_local", env="staging"))
    session.add_all([
        WaTemplate(name="payment_reminder_v2", status="APPROVED"),
        WaTemplate(name="payment_reminder_v3", status="REJECTED", rejection_reason="promotional wording"),
        AppConfig(key="messaging.default_template", scope="global", env="staging", value="payment_reminder_v2"),
    ])
    session.flush()
    return session
