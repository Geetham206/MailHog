"""Config adapter: read via GET /admin/config; apply only with an approved approval group,
never to production (ProductionWriteForbidden)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx

from resolve.core import approvals
from resolve.core.db import session_scope
from resolve.core.enums import Env
from resolve.core.policy import assert_not_production
from resolve.core.settings import get_settings


class ApprovalRequired(PermissionError):
    pass


class CollectProConfigAdapter:
    def __init__(self, base_url: str | None = None, admin_token: str | None = None, timeout_s: float = 15.0):
        s = get_settings()
        self.base_url = base_url or s.collectpro_base_url
        self.admin_token = admin_token or s.collectpro_admin_token
        self.timeout_s = timeout_s

    def read(self, key: str, scope: str, *, env: Env = Env.staging) -> dict:
        env = Env(env)
        with httpx.Client(base_url=self.base_url, timeout=self.timeout_s) as client:
            resp = client.get(f"/admin/config/{key}", params={"scope": scope or "global", "env": env.value})
        if resp.status_code == 404:
            return {"key": key, "scope": scope, "env": env.value, "value": None, "found": False}
        resp.raise_for_status()
        return {**resp.json(), "found": True}

    def apply(self, key: str, scope: str, value: Any, *, env: Env, approval_group_id: UUID) -> dict:
        env = Env(env)
        assert_not_production(env, f"config change {key}")
        with session_scope() as db:
            outcome = approvals.group_outcome(db, approval_group_id)
        if outcome != "approved":
            raise ApprovalRequired(f"approval group {approval_group_id} is {outcome}, not approved")
        with httpx.Client(base_url=self.base_url, timeout=self.timeout_s) as client:
            resp = client.put(
                f"/admin/config/{key}",
                json={"scope": scope or "global", "value": value, "env": env.value},
                headers={"X-Admin-Token": self.admin_token},
            )
        resp.raise_for_status()
        return {**resp.json(), "approval_group_id": str(approval_group_id)}
