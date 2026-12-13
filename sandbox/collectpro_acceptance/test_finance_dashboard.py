"""BR-FIN-002: Collected amount = sum of SUCCESS payments net of REVERSED, bucketed by IST business day."""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import date, timedelta

import pytest
from conftest import IST, ist

from collectpro.services.dashboard import daily_collections


def test_daily_collections_ist_business_day(db, ledger):
    ledger.pay(1000, ist(2026, 11, 30, 0, 30))   # 19:00 UTC on 29 Nov
    ledger.pay(400, ist(2026, 11, 30, 5, 15))    # 23:45 UTC on 29 Nov
    ledger.pay(500, ist(2026, 11, 30, 13, 0))
    ledger.pay(200, ist(2026, 11, 30, 23, 50))
    ledger.pay(300, ist(2026, 11, 29, 22, 0))

    day = daily_collections(db, date(2026, 11, 30))
    assert day["collected_amount"] == pytest.approx(2100.0), (
        f"2026-11-30: expected 2100.00 (IST business day), got {day['collected_amount']:.2f}"
    )
    assert day["payment_count"] == 4

    prev = daily_collections(db, date(2026, 11, 29))
    assert prev["collected_amount"] == pytest.approx(300.0), (
        f"2026-11-29: expected 300.00 (IST business day), got {prev['collected_amount']:.2f}"
    )


def test_daily_collections_net_of_reversals(db, ledger):
    ledger.pay(2000, ist(2026, 11, 27, 11, 0))
    ledger.pay(700, ist(2026, 11, 27, 14, 0), status="REVERSED")
    ledger.pay(300, ist(2026, 11, 27, 15, 0), status="PENDING")

    day = daily_collections(db, date(2026, 11, 27))
    assert day["collected_amount"] == pytest.approx(2000.0), (
        f"2026-11-27: expected 2000.00 (SUCCESS net of REVERSED), got {day['collected_amount']:.2f}"
    )
    assert day["payment_count"] == 1


def test_dashboard_matches_ledger_multi_day(db, ledger):
    rng = random.Random(42)
    start = date(2026, 11, 25)
    expected: dict[date, int] = defaultdict(int)
    for offset in range(9):
        d = start + timedelta(days=offset)
        for _ in range(20):
            hh, mm = rng.randint(0, 23), rng.randint(0, 59)
            amount = rng.randrange(100, 5000, 50)
            r = rng.random()
            status = "SUCCESS" if r < 0.85 else ("REVERSED" if r < 0.95 else "PENDING")
            at = ist(d.year, d.month, d.day, hh, mm)
            ledger.pay(amount, at, status=status, account_id=rng.choice([1, 2]))
            if status == "SUCCESS":
                expected[at.astimezone(IST).date()] += amount

    mismatches = []
    for offset in range(9):
        d = start + timedelta(days=offset)
        actual = daily_collections(db, d)["collected_amount"]
        if abs(actual - expected[d]) > 0.005:
            mismatches.append(f"{d.isoformat()}: expected {expected[d]:.2f}, actual {actual:.2f}")
    assert not mismatches, "dashboard does not match ledger (BR-FIN-002):\n" + "\n".join(mismatches)
