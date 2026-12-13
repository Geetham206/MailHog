"""Deterministic seed data for CollectPro (fixed random seed, fixed calendar).

30 days of history ending 2026-12-12. Seeded situations (see sandbox/GROUND_TRUTH.md in the
Resolve repo for what they mean): an early-morning IST auto-debit batch on 2026-11-30, reversals on
a few other days, duplicate gateway payments, a rejected WhatsApp template, productivity data and
calling-window blocks for teams North (19:00) and West-2 (18:00).

    python -m seed.seed_db           # seeds the DB at COLLECTPRO_DATABASE_URL if it is empty
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from collectpro.models import (
    Account,
    Agent,
    AgentActivity,
    AppConfig,
    CallAttempt,
    CallingPolicy,
    Customer,
    Payment,
    Team,
    WaMessage,
    WaTemplate,
)

SEED = 20261130
IST = ZoneInfo("Asia/Kolkata")
END_DAY = date(2026, 12, 12)
DAYS = 30
START_DAY = END_DAY - timedelta(days=DAYS - 1)  # 2026-11-13

EARLY_BATCH_DAY = date(2026, 11, 30)  # NACH auto-debit batch ran 02:00-05:15 IST
REVERSAL_DAYS = [date(2026, 11, 20), date(2026, 11, 27), date(2026, 12, 2), date(2026, 12, 8)]
NO_REVERSAL_DAYS = {date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1)}
DUP_DAYS = [date(2026, 11, 16), date(2026, 11, 22), date(2026, 11, 28), date(2026, 12, 3),
            date(2026, 12, 5), date(2026, 12, 9), date(2026, 12, 11)]
TEMPLATE_SWITCH_AT = datetime(2026, 12, 4, 10, 0, tzinfo=IST)  # default template changed to v3

FIRST = ["Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Ishaan", "Kabir", "Rohan",
         "Ananya", "Diya", "Saanvi", "Aadhya", "Kavya", "Meera", "Priya", "Neha", "Pooja", "Riya",
         "Farhan", "Imran", "Sana", "Zoya", "Harpreet", "Gurpreet", "Simran", "Joseph", "Maria", "Thomas",
         "Lakshmi", "Venkat", "Suresh", "Ramesh", "Deepa", "Anil", "Sunita", "Manoj", "Rekha", "Vikram"]
LAST = ["Sharma", "Verma", "Patel", "Iyer", "Nair", "Reddy", "Khan", "Singh", "Gupta", "Mehta",
        "Joshi", "Desai", "Kulkarni", "Chatterjee", "Banerjee", "Das", "Menon", "Pillai", "Rao", "Bhat",
        "Shaikh", "Fernandes", "D'Souza", "Kapoor", "Malhotra", "Agarwal", "Mishra", "Pandey", "Yadav", "Gill"]
TEAMS = [("North", time(8, 0), time(19, 0)), ("West-2", time(8, 0), time(18, 0))]


def _ist(day: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm, ss), tzinfo=IST).astimezone(UTC)


def _days():
    return [START_DAY + timedelta(days=i) for i in range(DAYS)]


def seed(session: Session) -> dict:
    rng = random.Random(SEED)
    counts: dict[str, int] = {}

    # --- teams, agents, policies
    teams = []
    for i, (name, _start, _end) in enumerate(TEAMS, start=1):
        t = Team(id=i, name=name)
        session.add(t)
        teams.append(t)
    # No ORM relationships: flush parents before children so FK order holds on Postgres.
    session.flush()
    for i, (_name, start, end) in enumerate(TEAMS, start=1):
        for env in ("staging", "production"):
            session.add(CallingPolicy(team_id=i, window_start=start, window_end=end, basis="customer_local", env=env))
    agents = []
    aid = 1
    for t in teams:
        for _ in range(12):
            agents.append(Agent(id=aid, name=f"{rng.choice(FIRST)} {rng.choice(LAST)}", team_id=t.id))
            aid += 1
    session.add_all(agents)
    session.flush()

    # --- customers & accounts
    customers, accounts = [], []
    for cid in range(1, 2001):
        region = "North" if rng.random() < 0.55 else "West-2"
        r = rng.random()
        tz = "Asia/Kolkata" if r < 0.94 else ("Asia/Dubai" if r < 0.98 else "Asia/Singapore")
        phone = f"+91{rng.choice('6789')}{rng.randint(0, 999_999_999):09d}"
        customers.append(Customer(id=cid, name=f"{rng.choice(FIRST)} {rng.choice(LAST)}", phone=phone,
                                  region=region, timezone=tz))
        accounts.append(Account(id=cid, customer_id=cid, outstanding=rng.randrange(8_000, 180_000, 100)))
    session.add_all(customers)
    session.flush()
    session.add_all(accounts)
    session.flush()
    counts["customers"] = len(customers)

    # --- payments
    payments: list[Payment] = []
    seq = 0

    def add_payment(day_dt: datetime, *, status="SUCCESS", channel=None, account=None, amount=None, ref=None):
        nonlocal seq
        seq += 1
        p = Payment(
            id=seq,
            account_id=account or rng.randint(1, 2000),
            amount=amount or rng.randrange(500, 25_050, 50),
            status=status,
            channel=channel or rng.choice(["upi", "upi", "upi", "card", "netbanking", "branch_cash"]),
            gateway_ref=ref or f"GW{day_dt:%y%m%d}{seq:06d}",
            created_at=day_dt,
        )
        payments.append(p)
        return p

    for day in _days():
        for _ in range(rng.randint(110, 160)):
            if rng.random() < 0.03 and day not in NO_REVERSAL_DAYS:
                hh, mm = rng.randint(0, 5), rng.randint(0, 29)  # late-night UPI
            else:
                hh, mm = rng.randint(6, 23), rng.randint(0, 59)
            status = "PENDING" if rng.random() < 0.02 else "SUCCESS"
            add_payment(_ist(day, hh, mm, rng.randint(0, 59)), status=status)
        if day == EARLY_BATCH_DAY:
            # NACH auto-debit batch: 32 payments between 02:00 and 05:15 IST, all SUCCESS.
            for _ in range(32):
                add_payment(_ist(day, rng.randint(2, 4), rng.randint(0, 59), rng.randint(0, 59)),
                            channel="nach_autodebit", amount=rng.randrange(2_000, 15_050, 50))
            add_payment(_ist(day, 5, 15, 0), channel="nach_autodebit", amount=4_500)
        if day in REVERSAL_DAYS:
            for _ in range(rng.randint(4, 7)):
                add_payment(_ist(day, rng.randint(10, 16), rng.randint(0, 59)), status="REVERSED",
                            channel=rng.choice(["upi", "card"]), amount=rng.randrange(1_000, 20_050, 50))
        if day in DUP_DAYS:
            first = add_payment(_ist(day, rng.randint(11, 18), rng.randint(0, 59), rng.randint(0, 50)),
                                channel="upi", amount=rng.randrange(1_500, 12_050, 50))
            replay_at = first.created_at + timedelta(seconds=rng.randint(20, 110))
            add_payment(replay_at, channel="upi", account=first.account_id, amount=first.amount,
                        ref=f"PGR{rng.randint(10**9, 10**10 - 1)}")
    session.add_all(payments)
    session.flush()
    counts["payments"] = len(payments)

    # --- calling window: call attempts
    attempts = []
    att_id = 0
    team_window = {t.id: (s, e) for t, (_n, s, e) in zip(teams, TEAMS, strict=True)}
    by_region: dict[str, list[Customer]] = {"North": [], "West-2": []}
    for c in customers:
        by_region[c.region].append(c)
    team_name = {t.id: t.name for t in teams}
    for day in _days():
        for agent in agents:
            pool = by_region[team_name[agent.team_id]]
            for _ in range(rng.randint(16, 24)):
                # IST minute between 08:00 and 20:45, skewed towards the evening rush
                minute = int(480 + (rng.random() ** 0.7) * 765)
                at = _ist(day, minute // 60, minute % 60, rng.randint(0, 59))
                cust = rng.choice(pool)
                local = at.astimezone(ZoneInfo(cust.timezone)).time()
                start, end = team_window[agent.team_id]
                if not (start <= local < end):
                    outcome, reason = "BLOCKED_POLICY", "outside_window"
                else:
                    outcome, reason = ("CONNECTED" if rng.random() < 0.36 else "NO_ANSWER"), None
                att_id += 1
                attempts.append(CallAttempt(id=att_id, agent_id=agent.id, customer_id=cust.id, attempted_at=at,
                                            outcome=outcome, block_reason=reason))
    session.add_all(attempts)
    session.flush()
    counts["call_attempts"] = len(attempts)

    # --- WhatsApp templates, config, messages
    session.add_all([
        WaTemplate(name="payment_reminder_v1", status="APPROVED"),
        WaTemplate(name="payment_reminder_v2", status="APPROVED"),
        WaTemplate(name="payment_reminder_v3", status="REJECTED",
                   rejection_reason="Category mismatch: promotional wording ('exclusive settlement offer') "
                                    "is not allowed in a UTILITY template"),
        WaTemplate(name="ptp_confirmation_v1", status="APPROVED"),
    ])
    session.flush()
    for env in ("staging", "production"):
        session.add_all([
            AppConfig(key="messaging.default_template", scope="global", env=env, value="payment_reminder_v3"),
            AppConfig(key="messaging.daily_send_limit", scope="global", env=env, value=5000),
            AppConfig(key="dashboard.cache_ttl_seconds", scope="global", env=env, value=300),
            AppConfig(key="dialer.pacing_ratio", scope="team:North", env=env, value=1.2),
            AppConfig(key="dialer.pacing_ratio", scope="team:West-2", env=env, value=1.2),
        ])
    messages = []
    mid = 0
    for day in _days():
        for _ in range(rng.randint(50, 70)):
            at = _ist(day, rng.randint(9, 19), rng.randint(0, 59), rng.randint(0, 59))
            cust = rng.randint(1, 2000)
            r = rng.random()
            if at < TEMPLATE_SWITCH_AT:
                template = "payment_reminder_v2"
                if r < 0.93:
                    status, err = "DELIVERED", None
                elif r < 0.97:
                    status, err = "SENT", None
                else:
                    status, err = "FAILED", "INVALID_NUMBER"
            else:
                template = "payment_reminder_v3"
                status, err = ("FAILED", "TEMPLATE_REJECTED") if r < 0.96 else ("FAILED", "INVALID_NUMBER")
            mid += 1
            messages.append(WaMessage(id=mid, customer_id=cust, template=template, status=status, error_code=err,
                                      created_at=at))
        # a few PTP confirmations (approved template) keep working throughout
        for _ in range(rng.randint(3, 8)):
            mid += 1
            at = _ist(day, rng.randint(10, 18), rng.randint(0, 59))
            messages.append(WaMessage(id=mid, customer_id=rng.randint(1, 2000), template="ptp_confirmation_v1",
                                      status="DELIVERED", created_at=at))
    session.add_all(messages)
    session.flush()
    counts["wa_messages"] = len(messages)

    # --- agent productivity (AGENT-PROD): ~30% after-call work, ~18% idle
    activity = []
    for day in _days():
        for agent in agents:
            logged = 8 * 3600
            acw = int(logged * min(max(rng.gauss(0.30, 0.025), 0.22), 0.38))
            idle = int(logged * min(max(rng.gauss(0.18, 0.02), 0.12), 0.24))
            breaks = int(logged * 0.08)
            talk = logged - acw - idle - breaks
            calls = rng.randint(95, 135)
            connects = int(calls * rng.uniform(0.30, 0.40))
            ptp = int(connects * rng.uniform(0.10, 0.20))
            activity.append(AgentActivity(agent_id=agent.id, day=day, talk_secs=talk, acw_secs=acw, idle_secs=idle,
                                          calls=calls, connects=connects, ptp_count=ptp))
    session.add_all(activity)
    counts["agent_activity"] = len(activity)
    session.flush()
    return counts


def main() -> None:
    from collectpro.db import get_engine, get_session, init_db

    init_db(get_engine())
    s = get_session()
    try:
        if s.query(Payment.id).first() is not None:
            print("already seeded")
            return
        print(seed(s))
        s.commit()
    finally:
        s.close()


if __name__ == "__main__":
    main()
