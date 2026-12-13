"""Generate 30 days of historical JSONL logs consistent with the seeded data.

Includes the signals for each seeded issue plus ordinary noise and a few red herrings
(e.g. a transient DB pool timeout on 2026-11-30 that recovered on retry).
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from collectpro.logging import format_record
from collectpro.models import Account, Agent, CallAttempt, Customer, Payment, Team, WaMessage
from collectpro.timeutil import as_utc
from seed.seed_db import END_DAY, IST, SEED, START_DAY, TEMPLATE_SWITCH_AT


def generate(session: Session, path: Path) -> int:
    rng = random.Random(SEED + 1)
    lines: list[tuple[datetime, str]] = []

    def rid() -> str:
        return f"req-{rng.getrandbits(48):012x}"

    def add(ts: datetime, level: str, service: str, event: str, msg: str, **fields) -> None:
        ts = as_utc(ts)
        lines.append((ts, format_record(ts=ts, level=level, service=service, event=event, msg=msg,
                                        request_id=fields.pop("request_id", None) or rid(), **fields)))

    # --- payments: webhooks (DUP-PAY replays share an upstream event id), reversals
    region = dict(session.query(Account.id, Customer.region).join(Customer, Customer.id == Account.customer_id))
    pays = session.query(Payment).order_by(Payment.created_at).all()
    prev = None
    prev_upstream = None
    for p in pays:
        ts = as_utc(p.created_at)
        upstream = f"evt_{rng.getrandbits(40):010x}"
        if prev is not None and prev.account_id == p.account_id and prev.amount == p.amount \
                and (ts - as_utc(prev.created_at)).total_seconds() <= 120 and p.channel == prev.channel:
            upstream = prev_upstream  # replayed webhook re-uses the upstream event id
            add(ts, "INFO", "payments", "payment.webhook_received", "gateway webhook processed",
                gateway_ref=p.gateway_ref, account_id=p.account_id, amount=float(p.amount), status="SUCCESS",
                channel=p.channel, upstream_event_id=upstream, delivery_attempt=2, team=region.get(p.account_id))
        else:
            add(ts, "INFO", "payments", "payment.webhook_received", "gateway webhook processed",
                gateway_ref=p.gateway_ref, account_id=p.account_id, amount=float(p.amount),
                status="PENDING" if p.status == "PENDING" else "SUCCESS", channel=p.channel,
                upstream_event_id=upstream, delivery_attempt=1, team=region.get(p.account_id))
        if p.status == "REVERSED":
            add(ts + timedelta(hours=rng.randint(2, 6), minutes=rng.randint(0, 59)), "WARNING", "payments",
                "payment.reversed", "payment reversed by gateway (chargeback)", gateway_ref=p.gateway_ref,
                account_id=p.account_id, amount=float(p.amount),
                reason=rng.choice(["chargeback", "insufficient_funds"]))
        prev, prev_upstream = p, upstream

    # --- dialer: blocked calls
    team_of_agent = dict(session.query(Agent.id, Team.name).join(Team, Team.id == Agent.team_id))
    window_end = {"North": "19:00", "West-2": "18:00"}
    tz_of = dict(session.query(Customer.id, Customer.timezone))
    for a in session.query(CallAttempt).filter(CallAttempt.outcome == "BLOCKED_POLICY"):
        team = team_of_agent[a.agent_id]
        local = as_utc(a.attempted_at).astimezone(ZoneInfo(tz_of[a.customer_id]))
        add(a.attempted_at, "INFO", "dialer", "dialer.call_blocked", "call blocked by calling policy",
            agent_id=a.agent_id, customer_id=a.customer_id, team=team, reason="outside_window",
            window_start="08:00", window_end=window_end[team], customer_local_time=local.strftime("%H:%M"),
            customer_timezone=tz_of[a.customer_id])

    # --- messaging: failures, template status change, config change
    for m in session.query(WaMessage).filter(WaMessage.status == "FAILED"):
        add(m.created_at, "ERROR" if m.error_code == "TEMPLATE_REJECTED" else "WARNING", "messaging",
            "wa.send_failed", f"WhatsApp send failed: {m.error_code}", customer_id=m.customer_id,
            template=m.template, error_code=m.error_code, provider="mockwa")
    add(TEMPLATE_SWITCH_AT, "INFO", "admin", "config.changed", "config messaging.default_template updated",
        key="messaging.default_template", scope="global", env="staging", old_value="payment_reminder_v2",
        new_value="payment_reminder_v3", changed_by="ops.automation")
    add(TEMPLATE_SWITCH_AT + timedelta(minutes=47), "WARNING", "messaging", "wa.template_status_changed",
        "provider changed template status", template="payment_reminder_v3", status="REJECTED",
        rejection_reason="Category mismatch: promotional wording is not allowed in a UTILITY template")

    # --- daily noise, dashboard timings, red herrings
    day = START_DAY
    while day <= END_DAY:
        base = datetime.combine(day, datetime.min.time(), tzinfo=IST)
        for h in range(24):
            add(base + timedelta(hours=h, minutes=0, seconds=rng.randint(0, 5)), "INFO", "api",
                "scheduler.heartbeat", "scheduler alive", jobs_due=rng.randint(0, 4))
        for _ in range(rng.randint(15, 30)):
            t = base + timedelta(hours=rng.randint(9, 20), minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))
            team = rng.choice([None, "North", "West-2"])
            add(t, "INFO", "dashboard", "dashboard.query", "collections tile computed", date=day.isoformat(),
                team=team, duration_ms=round(rng.uniform(35, 280), 1), payment_count=rng.randint(80, 170))
        for _ in range(rng.randint(40, 80)):
            t = base + timedelta(hours=rng.randint(8, 21), minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))
            path_ = rng.choice(["/dashboard/collections", "/dialer/can-call", "/messaging/messages", "/reports",
                                "/messaging/templates"])
            add(t, "INFO", "api", "http.request", f"GET {path_} 200", method="GET", path=path_, status=200,
                duration_ms=round(rng.uniform(5, 160), 1))
        if rng.random() < 0.25:
            t = base + timedelta(hours=rng.randint(10, 18), minutes=rng.randint(0, 59))
            add(t, "WARNING", "payments", "gateway.latency_high", "payment gateway p95 latency above 2s",
                p95_ms=rng.randint(2100, 3900))
        day += timedelta(days=1)

    # Red herring: transient pool timeout on the morning of 2026-11-30 (recovered on retry).
    t = datetime(2026, 11, 30, 9, 11, 42, tzinfo=IST)
    add(t, "WARNING", "dashboard", "db.pool_timeout", "timed out acquiring DB connection; retrying",
        pool_size=10, waited_ms=5000, attempt=1)
    add(t + timedelta(seconds=2), "INFO", "dashboard", "db.retry_succeeded", "DB connection acquired on retry",
        attempt=2)
    add(datetime(2026, 12, 7, 23, 5, tzinfo=IST), "ERROR", "api", "http.error", "GET /reports failed",
        path="/reports", error="TimeoutError")

    lines.sort(key=lambda x: x[0])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for _, line in lines:
            fh.write(line + "\n")
    return len(lines)


def main() -> None:
    from collectpro.db import get_session
    from collectpro.logging import log_path

    s = get_session()
    try:
        print(generate(s, log_path()), "lines written")
    finally:
        s.close()


if __name__ == "__main__":
    main()
