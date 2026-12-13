"""Collections dashboard KPIs."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from collectpro.models import Account, Agent, AgentActivity, Customer, Payment, Team


def _team_id(session: Session, team: str | None) -> int | None:
    if not team:
        return None
    t = session.query(Team).filter(Team.name == team).one_or_none()
    return t.id if t else -1


def collected_for_day(session: Session, day: date, team: str | None = None) -> tuple[Decimal, int]:
    """Sum of settled payments for the day, and how many there were."""
    # Fetch a small window around the day and aggregate in Python, which keeps the
    # query portable across the databases we run on.
    start = datetime.combine(day - timedelta(days=1), time.min, tzinfo=UTC)
    end = datetime.combine(day + timedelta(days=2), time.min, tzinfo=UTC)
    q = (
        session.query(Payment.amount, Payment.status, Payment.created_at)
        .join(Account, Account.id == Payment.account_id)
        .join(Customer, Customer.id == Account.customer_id)
        .filter(Payment.created_at >= start, Payment.created_at < end)
    )
    if team:
        q = q.filter(Customer.region == team)

    total = Decimal("0")
    count = 0
    for amount, status, created_at in q:
        if status == "PENDING":  # not settled yet
            continue
        if created_at.date() != day:
            continue
        total += Decimal(str(amount))
        count += 1
    return total, count


def ptp_count_for_day(session: Session, day: date, team: str | None = None) -> int:
    q = session.query(func.coalesce(func.sum(AgentActivity.ptp_count), 0)).filter(AgentActivity.day == day)
    team_id = _team_id(session, team)
    if team_id is not None:
        q = q.join(Agent, Agent.id == AgentActivity.agent_id).filter(Agent.team_id == team_id)
    return int(q.scalar() or 0)


def total_outstanding(session: Session, team: str | None = None) -> Decimal:
    q = session.query(func.coalesce(func.sum(Account.outstanding), 0)).join(
        Customer, Customer.id == Account.customer_id
    )
    if team:
        q = q.filter(Customer.region == team)
    return Decimal(str(q.scalar() or 0))


def daily_collections(session: Session, day: date, team: str | None = None) -> dict:
    collected, count = collected_for_day(session, day, team)
    outstanding = total_outstanding(session, team)
    recovery = (collected / outstanding * 100) if outstanding else Decimal("0")
    return {
        "date": day.isoformat(),
        "team": team,
        "collected_amount": float(round(collected, 2)),
        "payment_count": count,
        "ptp_count": ptp_count_for_day(session, day, team),
        "recovery_pct": float(round(recovery, 2)),
    }
