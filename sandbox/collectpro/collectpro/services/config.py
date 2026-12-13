"""Application configuration (`app_config`) plus the calling-policy keys.

Keys `calling_policy.window_start` / `calling_policy.window_end` with scope `team:<name>` read and
write the `calling_policy` table, so the dialer window is managed like any other config.
"""

from __future__ import annotations

from datetime import time

from sqlalchemy.orm import Session

from collectpro.models import AppConfig, CallingPolicy, Team

CALLING_POLICY_KEYS = {"calling_policy.window_start", "calling_policy.window_end"}


class ConfigNotFound(KeyError):
    pass


def _team_from_scope(session: Session, scope: str) -> Team:
    if not scope.startswith("team:"):
        raise ConfigNotFound("calling_policy keys need scope 'team:<name>'")
    team = session.query(Team).filter(Team.name == scope.split(":", 1)[1]).one_or_none()
    if team is None:
        raise ConfigNotFound(f"unknown team in scope {scope!r}")
    return team


def get_config(session: Session, key: str, scope: str = "global", env: str = "staging"):
    if key in CALLING_POLICY_KEYS:
        team = _team_from_scope(session, scope)
        policy = session.get(CallingPolicy, {"team_id": team.id, "env": env})
        if policy is None:
            raise ConfigNotFound(key)
        value = policy.window_start if key.endswith("window_start") else policy.window_end
        return value.strftime("%H:%M")
    row = session.get(AppConfig, {"key": key, "scope": scope, "env": env})
    if row is None:
        raise ConfigNotFound(key)
    return row.value


def set_config(session: Session, key: str, scope: str, value, env: str = "staging"):
    """Returns the previous value (or None)."""
    if key in CALLING_POLICY_KEYS:
        team = _team_from_scope(session, scope)
        policy = session.get(CallingPolicy, {"team_id": team.id, "env": env})
        if policy is None:
            raise ConfigNotFound(key)
        hh, mm = str(value).split(":")[:2]
        new = time(int(hh), int(mm))
        if key.endswith("window_start"):
            old, policy.window_start = policy.window_start, new
        else:
            old, policy.window_end = policy.window_end, new
        session.flush()
        return old.strftime("%H:%M")
    row = session.get(AppConfig, {"key": key, "scope": scope, "env": env})
    old = row.value if row else None
    if row is None:
        session.add(AppConfig(key=key, scope=scope, env=env, value=value))
    else:
        row.value = value
    session.flush()
    return old
