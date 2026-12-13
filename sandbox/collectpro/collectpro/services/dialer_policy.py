"""Calling-window policy: may an agent call a customer at a given instant?

The window is evaluated in the customer's local time (basis `customer_local`), per BR-COMP-007.
"""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from collectpro.models import Agent, CallingPolicy, Customer, Team
from collectpro.timeutil import as_utc


def get_policy(session: Session, team_id: int, env: str = "staging") -> CallingPolicy | None:
    return session.get(CallingPolicy, {"team_id": team_id, "env": env})


def within_window(local_time: time, start: time, end: time) -> bool:
    """Window is [start, end): a call at exactly `end` is outside."""
    return start <= local_time < end


def can_call(session: Session, agent_id: int, customer_id: int, at: datetime, env: str = "staging") -> dict:
    agent = session.get(Agent, agent_id)
    customer = session.get(Customer, customer_id)
    if agent is None or customer is None:
        return {"allowed": False, "reason": "unknown_agent_or_customer", "window": None}
    policy = get_policy(session, agent.team_id, env)
    team = session.get(Team, agent.team_id)
    if policy is None:
        return {"allowed": False, "reason": "no_policy", "window": None}

    tz = ZoneInfo(customer.timezone or "Asia/Kolkata")
    local = as_utc(at).astimezone(tz)
    allowed = within_window(local.time(), policy.window_start, policy.window_end)
    window = {
        "team": team.name if team else None,
        "start": policy.window_start.strftime("%H:%M"),
        "end": policy.window_end.strftime("%H:%M"),
        "basis": policy.basis,
        "customer_timezone": customer.timezone,
        "customer_local_time": local.strftime("%H:%M"),
    }
    return {"allowed": allowed, "reason": "within_window" if allowed else "outside_window", "window": window}
