"""Dashboard KPI tests (midday payments in a single business day)."""

from datetime import date

import pytest

from collectpro.models import AgentActivity, Payment
from collectpro.services.dashboard import daily_collections, ptp_count_for_day, total_outstanding
from tests.conftest import utc

DAY = date(2026, 12, 1)


def _pay(session, pid, account_id, amount, status="SUCCESS", hh=12):
    session.add(Payment(id=pid, account_id=account_id, amount=amount, status=status, channel="upi",
                        gateway_ref=f"GW{pid:06d}", created_at=utc(2026, 12, 1, hh, 0)))


@pytest.fixture
def day_data(world):
    _pay(world, 1, 1, 1000)
    _pay(world, 2, 1, 2500, hh=15)
    _pay(world, 3, 2, 800, hh=11)
    _pay(world, 4, 3, 400, status="PENDING", hh=13)
    world.add_all([
        AgentActivity(agent_id=1, day=DAY, talk_secs=10000, acw_secs=8000, idle_secs=5000, calls=100,
                      connects=35, ptp_count=6),
        AgentActivity(agent_id=2, day=DAY, talk_secs=9000, acw_secs=9000, idle_secs=6000, calls=90,
                      connects=30, ptp_count=4),
    ])
    world.flush()
    return world


def test_collected_amount_and_count(day_data):
    result = daily_collections(day_data, DAY)
    assert result["date"] == "2026-12-01"
    assert result["collected_amount"] == pytest.approx(4300.0)
    assert result["payment_count"] == 3


def test_pending_payments_are_not_counted(day_data):
    result = daily_collections(day_data, DAY, team="North")
    assert result["collected_amount"] == pytest.approx(3500.0)
    assert result["payment_count"] == 2


def test_team_filter(day_data):
    result = daily_collections(day_data, DAY, team="West-2")
    assert result["collected_amount"] == pytest.approx(800.0)
    assert result["payment_count"] == 1


def test_ptp_count(day_data):
    assert ptp_count_for_day(day_data, DAY) == 10
    assert ptp_count_for_day(day_data, DAY, team="North") == 6
    assert ptp_count_for_day(day_data, DAY, team="Nowhere") == 0


def test_recovery_pct(day_data):
    assert float(total_outstanding(day_data)) == pytest.approx(200000.0)
    result = daily_collections(day_data, DAY, team="North")
    assert result["recovery_pct"] == pytest.approx(round(3500 / 150000 * 100, 2))


def test_empty_day(day_data):
    result = daily_collections(day_data, date(2026, 12, 5))
    assert result["collected_amount"] == 0.0
    assert result["payment_count"] == 0
    assert result["ptp_count"] == 0
