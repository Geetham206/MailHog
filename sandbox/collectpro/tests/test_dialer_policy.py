from datetime import time

from collectpro.services.dialer_policy import can_call, within_window
from tests.conftest import utc


def test_within_window_is_half_open():
    assert within_window(time(8, 0), time(8, 0), time(19, 0))
    assert within_window(time(18, 59), time(8, 0), time(19, 0))
    assert not within_window(time(19, 0), time(8, 0), time(19, 0))
    assert not within_window(time(7, 59), time(8, 0), time(19, 0))


def test_call_allowed_during_the_day(world):
    result = can_call(world, agent_id=1, customer_id=1, at=utc(2026, 12, 1, 11, 30))
    assert result["allowed"] is True
    assert result["reason"] == "within_window"
    assert result["window"]["team"] == "North"


def test_call_blocked_late_evening(world):
    result = can_call(world, agent_id=1, customer_id=1, at=utc(2026, 12, 1, 21, 0))
    assert result["allowed"] is False
    assert result["reason"] == "outside_window"


def test_window_details_are_reported(world):
    result = can_call(world, agent_id=2, customer_id=2, at=utc(2026, 12, 1, 9, 0))
    assert result["window"]["start"] == "08:00"
    assert result["window"]["end"] == "19:00"
    assert result["window"]["basis"] == "customer_local"
    assert result["window"]["customer_local_time"] == "09:00"


def test_customer_timezone_is_used(world):
    # 06:00 IST is 04:30 in Dubai: outside the window for the Dubai customer.
    result = can_call(world, agent_id=1, customer_id=3, at=utc(2026, 12, 1, 6, 0))
    assert result["allowed"] is False
    assert result["window"]["customer_timezone"] == "Asia/Dubai"


def test_unknown_customer_is_refused(world):
    result = can_call(world, agent_id=1, customer_id=999, at=utc(2026, 12, 1, 11, 0))
    assert result == {"allowed": False, "reason": "unknown_agent_or_customer", "window": None}


def test_missing_policy_is_refused(world):
    result = can_call(world, agent_id=1, customer_id=1, at=utc(2026, 12, 1, 11, 0), env="production")
    assert result["allowed"] is False
    assert result["reason"] == "no_policy"
