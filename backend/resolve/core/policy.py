"""Policy Gate (CONTRACTS §7): loads infra/policy.yaml and decides allow / deny / needs_approval.

Rule matcher keys (all present keys must match):
  tool:           tool name, or a list of names
  args.<path>:    dotted path into the tool args; equality (a list value means "one of").
                  `args.env` falls back to the context env when the args carry no env.
  role_in:        acting role is one of the list
  role_not_in:    acting role is not one of the list
  rule_tag:       args.business_rule_codes references a business rule whose tags include it
  tier:           tool tier equals (or is one of)
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import yaml
from pydantic import BaseModel

from resolve.core.enums import Env, Role, ToolTier
from resolve.core.settings import get_settings


class ProductionWriteForbidden(Exception):
    """Raised by any write-capable adapter when asked to write to env=production."""


def assert_not_production(env: Env | str, action: str = "write") -> None:
    if str(env) == Env.production.value:
        raise ProductionWriteForbidden(f"{action} against production is forbidden (C-10)")


class PolicyContext(BaseModel):
    case_id: UUID | None = None
    acting_user_id: UUID | None = None
    acting_role: Role
    env: Env = Env.sandbox
    steps_used: int = 0
    cost_used_usd: float = 0


class PolicyDecision(BaseModel):
    outcome: Literal["allow", "deny", "needs_approval"]
    reason: str
    approver_roles: list[Role] = []


# ---------------------------------------------------------------- loading
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _interpolate(raw: str) -> str:
    settings = get_settings()

    def sub(m: re.Match) -> str:
        name, default = m.group(1), m.group(2)
        val = os.environ.get(name)
        if val is None:
            val = getattr(settings, name.lower(), None)
        if val is None:
            val = default if default is not None else ""
        val = str(val).split(" #", 1)[0].strip()
        return val

    return _VAR.sub(sub, raw)


def load_policy_text(raw: str) -> dict:
    data = yaml.safe_load(_interpolate(raw)) or {}
    data.setdefault("defaults", {})
    data.setdefault("budgets", {})
    data.setdefault("rules", [])
    data["tools"] = data.get("tools") or {}
    return data


_lock = threading.Lock()


@lru_cache(maxsize=1)
def load_policy(path: str | None = None) -> dict:
    p = Path(path or get_settings().policy_file)
    if not p.exists():  # local dev fallback: repo-relative
        alt = Path(__file__).resolve().parents[3] / "infra" / "policy.yaml"
        p = alt if alt.exists() else p
    with _lock:
        return load_policy_text(p.read_text(encoding="utf-8"))


def reload_policy() -> dict:
    load_policy.cache_clear()
    return load_policy()


# ---------------------------------------------------------------- rule-tag lookup
RuleTagResolver = Callable[[list[str]], set[str]]


def _db_rule_tags(codes: list[str]) -> set[str]:
    if not codes:
        return set()
    from sqlalchemy import select

    from resolve.core.db import session_scope
    from resolve.core.models import BusinessRule

    with session_scope() as db:
        rows = db.execute(select(BusinessRule.tags).where(BusinessRule.code.in_(codes))).scalars().all()
    return {t for tags in rows for t in (tags or [])}


_rule_tag_resolver: RuleTagResolver = _db_rule_tags


def set_rule_tag_resolver(fn: RuleTagResolver) -> None:
    global _rule_tag_resolver
    _rule_tag_resolver = fn


# ---------------------------------------------------------------- matching
_MISSING = object()


def _dig(args: dict, path: str) -> Any:
    cur: Any = args
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return _MISSING
    return cur


def _eq(actual: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        return any(_eq(actual, e) for e in expected)
    if isinstance(expected, bool) or isinstance(actual, bool):
        return bool(actual) is expected if isinstance(expected, bool) else actual == expected
    return str(actual) == str(expected)


def _matches(when: dict, ctx: PolicyContext, tool_name: str, tier: ToolTier, args: dict) -> bool:
    role = ctx.acting_role.value
    for key, expected in (when or {}).items():
        if key == "tool":
            names = expected if isinstance(expected, list) else [expected]
            if tool_name not in names:
                return False
        elif key == "tier":
            tiers = expected if isinstance(expected, list) else [expected]
            if tier.value not in [str(t) for t in tiers]:
                return False
        elif key == "role_in":
            if role not in [str(r) for r in expected]:
                return False
        elif key == "role_not_in":
            if role in [str(r) for r in expected]:
                return False
        elif key == "rule_tag":
            codes = args.get("business_rule_codes") or []
            if isinstance(codes, str):
                codes = [codes]
            tags = _rule_tag_resolver([str(c) for c in codes])
            wanted = expected if isinstance(expected, list) else [expected]
            if not any(w in tags for w in wanted):
                return False
        elif key.startswith("args."):
            path = key[len("args.") :]
            actual = _dig(args, path)
            if actual is _MISSING and path == "env":
                actual = ctx.env.value
            if actual is _MISSING or not _eq(actual, expected):
                return False
        else:  # unknown matcher key: fail closed (rule does not match)
            return False
    return True


def _roles(values: list | None) -> list[Role]:
    out: list[Role] = []
    for v in values or []:
        try:
            r = Role(str(v))
        except ValueError:
            continue
        if r not in out:
            out.append(r)
    return out


# ---------------------------------------------------------------- public API
def check_tool(ctx: PolicyContext, tool_name: str, tier: ToolTier, args: dict) -> PolicyDecision:
    policy = load_policy()
    args = args or {}
    tier = ToolTier(policy["tools"].get(tool_name, {}).get("tier", tier))

    if tier == ToolTier.forbidden:
        return PolicyDecision(outcome="deny", reason="tool is forbidden by policy")

    budgets = policy["budgets"]
    max_steps = budgets.get("max_steps_per_job")
    max_cost = budgets.get("max_cost_per_case_usd")
    if max_steps not in (None, "") and ctx.steps_used >= int(max_steps):
        return PolicyDecision(outcome="deny", reason="budget_exceeded")
    if max_cost not in (None, "") and float(ctx.cost_used_usd) >= float(max_cost):
        return PolicyDecision(outcome="deny", reason="budget_exceeded")

    for rule in policy["rules"]:
        if _matches(rule.get("when") or {}, ctx, tool_name, tier, args):
            outcome = rule.get("outcome", "deny")
            roles = _roles(rule.get("approver_roles"))
            if tool_name == "mark_decision_agreed":
                roles = _roles([*roles, *(args.get("approvers") or [])])
            return PolicyDecision(
                outcome=outcome,
                reason=str(rule.get("reason") or f"policy rule matched ({outcome})"),
                approver_roles=roles if outcome == "needs_approval" else [],
            )

    default = policy["defaults"].get(tier.value, "deny")
    if default == "needs_approval":
        return PolicyDecision(outcome="needs_approval", reason=f"tier {tier.value} requires approval",
                              approver_roles=[Role.ops_manager])
    return PolicyDecision(outcome=default, reason=f"default for tier {tier.value}")
