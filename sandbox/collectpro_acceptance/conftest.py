"""Acceptance fixtures (finance + compliance). Self-contained SQLite worlds, no network.

These tests encode the business rules (BR-FIN-002, BR-COMP-007) independently of CollectPro's
implementation; they import only the public service functions.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from collectpro.models import Account, Agent, Base, CallingPolicy, Customer, Payment, Team

IST = ZoneInfo("Asia/Kolkata")


def ist(y: int, m: int, d: int, hh: int = 0, mm: int = 0) -> datetime:
    """An IST wall-clock time as an aware UTC datetime (SQLite stores UTC wall time)."""
    return datetime(y, m, d, hh, mm, tzinfo=IST).astimezone(UTC)


class Ledger:
    def __init__(self, session):
        self.session = session
        self.next_id = 1

    def pay(self, amount: int, at: datetime, status: str = "SUCCESS", account_id: int = 1) -> None:
        self.session.add(Payment(id=self.next_id, account_id=account_id, amount=amount, status=status,
                                 channel="upi", gateway_ref=f"ACC{self.next_id:06d}", created_at=at))
        self.next_id += 1
        self.session.flush()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, future=True, expire_on_commit=False)()
    s.add(Team(id=1, name="North"))
    s.add(Agent(id=1, name="Agent North", team_id=1))
    s.add_all([
        Customer(id=1, name="IST Customer", phone="+919811111111", region="North", timezone="Asia/Kolkata"),
        Customer(id=2, name="Dubai Customer", phone="+971501111111", region="North", timezone="Asia/Dubai"),
    ])
    s.add_all([Account(id=1, customer_id=1, outstanding=500000), Account(id=2, customer_id=2, outstanding=500000)])
    s.add(CallingPolicy(team_id=1, window_start=time(8, 0), window_end=time(19, 0), basis="customer_local",
                        env="staging"))
    s.flush()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


@pytest.fixture
def ledger(db):
    return Ledger(db)
