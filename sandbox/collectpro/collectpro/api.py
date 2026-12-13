"""CollectPro HTTP API (port 8100)."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from collectpro import __version__
from collectpro import logging as applog
from collectpro.db import get_engine, get_session
from collectpro.services import config as config_svc
from collectpro.services import dashboard, dialer_policy, messaging, reports
from collectpro.timeutil import today_ist

APP_ENV = os.environ.get("COLLECTPRO_ENV", "staging")

app = FastAPI(title="CollectPro", version=__version__)


def db() -> Iterator[Session]:
    s = get_session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


@app.middleware("http")
async def access_log(request: Request, call_next):
    rid = request.headers.get("x-request-id") or applog.new_request_id()
    token = applog.request_id_var.set(rid)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        applog.error("api", "http.error", f"{request.method} {request.url.path} failed",
                     path=request.url.path, error=type(exc).__name__)
        raise
    finally:
        applog.request_id_var.reset(token)
    if request.url.path != "/health":
        dur = round((time.perf_counter() - started) * 1000, 1)
        applog.log("INFO", "api", "http.request", f"{request.method} {request.url.path} {response.status_code}",
                   request_id=rid, method=request.method, path=request.url.path,
                   status=response.status_code, duration_ms=dur)
    response.headers["x-request-id"] = rid
    return response


@app.get("/health")
def health() -> dict:
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "version": __version__, "env": APP_ENV}


@app.get("/dashboard/collections")
def collections(
    date_: date | None = Query(default=None, alias="date"),
    team: str | None = None,
    s: Session = Depends(db),
) -> dict:
    day = date_ or today_ist()
    started = time.perf_counter()
    result = dashboard.daily_collections(s, day, team)
    applog.info("dashboard", "dashboard.query", "collections tile computed", date=day.isoformat(), team=team,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
                payment_count=result["payment_count"])
    return result


@app.get("/dialer/can-call")
def can_call(agent_id: int, customer_id: int, at: datetime | None = None, s: Session = Depends(db)) -> dict:
    at = at or datetime.now().astimezone()
    result = dialer_policy.can_call(s, agent_id, customer_id, at, env=APP_ENV)
    if not result["allowed"]:
        w = result.get("window") or {}
        applog.info("dialer", "dialer.call_blocked", "call blocked by calling policy", agent_id=agent_id,
                    customer_id=customer_id, reason=result["reason"], window_end=w.get("end"), team=w.get("team"),
                    customer_local_time=w.get("customer_local_time"))
    return result


@app.get("/messaging/messages")
def messages(status: str | None = None, since: datetime | None = None, limit: int = Query(200, le=1000),
             s: Session = Depends(db)) -> list[dict]:
    return messaging.list_messages(s, status=status, since=since, limit=limit)


@app.get("/messaging/templates")
def templates(s: Session = Depends(db)) -> dict:
    return {"default_template": messaging.default_template(s, APP_ENV), "templates": messaging.list_templates(s)}


@app.get("/reports")
def list_reports() -> dict:
    return {"reports": reports.list_reports(), "export_supported": False}


@app.get("/admin/config/{key}")
def read_config(key: str, scope: str = "global", env: str = APP_ENV, s: Session = Depends(db)) -> dict:
    try:
        value = config_svc.get_config(s, key, scope, env)
    except config_svc.ConfigNotFound as exc:
        raise HTTPException(404, f"config not found: {exc}") from exc
    return {"key": key, "scope": scope, "env": env, "value": value}


class ConfigWrite(BaseModel):
    scope: str = "global"
    value: Any
    env: str = "staging"


@app.put("/admin/config/{key}")
def write_config(key: str, body: ConfigWrite, x_admin_token: str | None = Header(default=None),
                 s: Session = Depends(db)) -> dict:
    if not x_admin_token or x_admin_token != os.environ.get("COLLECTPRO_ADMIN_TOKEN", "dev-admin-token"):
        raise HTTPException(401, "invalid admin token")
    if body.env == "production":
        applog.warning("admin", "config.write_rejected", "production config writes are not allowed via API",
                       key=key, scope=body.scope)
        raise HTTPException(403, "production config cannot be changed through this API")
    try:
        old = config_svc.set_config(s, key, body.scope, body.value, body.env)
    except config_svc.ConfigNotFound as exc:
        raise HTTPException(404, f"config not found: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    applog.info("admin", "config.changed", f"config {key} updated", key=key, scope=body.scope, env=body.env,
                old_value=old, new_value=body.value)
    return {"key": key, "scope": body.scope, "env": body.env, "old_value": old, "value": body.value}
