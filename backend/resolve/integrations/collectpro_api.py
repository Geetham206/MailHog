"""CollectPro HTTP API adapter (GET only). env=staging → COLLECTPRO_BASE_URL; production → raise."""

from __future__ import annotations

from typing import Literal

import httpx

from resolve.core.enums import Env
from resolve.core.policy import ProductionWriteForbidden
from resolve.core.settings import get_settings

MAX_BODY_CHARS = 200_000


class CollectProApiAdapter:
    def __init__(self, base_urls: dict[str, str] | None = None, timeout_s: float = 15.0):
        s = get_settings()
        # Production is deliberately not configured: the agent never talks to production.
        self.base_urls = base_urls or {Env.staging.value: s.collectpro_base_url, Env.sandbox.value: s.collectpro_base_url}
        self.timeout_s = timeout_s

    def call(self, method: Literal["GET"], path: str, params: dict | None = None, *, env: Env = Env.staging) -> dict:
        if str(method).upper() != "GET":
            raise PermissionError("only GET is allowed through the app API adapter")
        env = Env(env)
        if env == Env.production:
            raise ProductionWriteForbidden("production API access is not configured for the agent (C-10)")
        if not path.startswith("/") or "://" in path or ".." in path:
            raise ValueError("path must be an absolute path on the app, e.g. /dashboard/collections")
        if path.startswith("/admin"):
            # admin reads go through the ConfigAdapter so they are policy-checked as config access
            raise PermissionError("use the config adapter for /admin endpoints")
        base = self.base_urls.get(env.value)
        if not base:
            raise ValueError(f"no base URL configured for env {env.value}")
        with httpx.Client(base_url=base, timeout=self.timeout_s) as client:
            resp = client.get(path, params={k: v for k, v in (params or {}).items() if v is not None})
        try:
            body = resp.json()
        except ValueError:
            body = resp.text[:MAX_BODY_CHARS]
        return {"status": resp.status_code, "url": str(resp.request.url), "body": body}
