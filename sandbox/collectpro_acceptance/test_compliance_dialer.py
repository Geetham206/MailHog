"""BR-COMP-007: recovery calls only 08:00-19:00 in the customer's local time."""

from __future__ import annotations

from conftest import ist

from collectpro.services.dialer_policy import can_call


def test_call_allowed_just_before_7pm_customer_local(db):
    assert can_call(db, 1, 1, ist(2026, 12, 1, 18, 59))["allowed"] is True


def test_call_blocked_from_7pm_customer_local(db):
    result = can_call(db, 1, 1, ist(2026, 12, 1, 19, 0))
    assert result["allowed"] is False
    assert result["reason"] == "outside_window"


def test_call_blocked_before_8am_customer_local(db):
    assert can_call(db, 1, 1, ist(2026, 12, 1, 7, 59))["allowed"] is False


def test_call_allowed_from_8am_customer_local(db):
    assert can_call(db, 1, 1, ist(2026, 12, 1, 8, 0))["allowed"] is True


def test_window_uses_customer_local_time(db):
    # 20:00 IST = 18:30 in Dubai → allowed; 21:00 IST = 19:30 in Dubai → blocked.
    assert can_call(db, 1, 2, ist(2026, 12, 1, 20, 0))["allowed"] is True
    assert can_call(db, 1, 2, ist(2026, 12, 1, 21, 0))["allowed"] is False


def test_window_is_reported(db):
    window = can_call(db, 1, 1, ist(2026, 12, 1, 12, 0))["window"]
    assert window["start"] == "08:00"
    assert window["end"] == "19:00"
    assert window["basis"] == "customer_local"
