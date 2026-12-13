"""DB access for the eval runner: the isolated resolve_test DB (USE_LIVE_DB=1 keeps the live demo DB)."""

from __future__ import annotations

import os

if os.environ.get("USE_LIVE_DB") != "1":   # e2e scenarios (Layer 6) run on the live demo DB
    os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", os.environ.get("DATABASE_URL", ""))

from decimal import Decimal  # noqa: E402

from sqlalchemy import text  # noqa: E402

from resolve.core.db import engine, session_scope  # noqa: E402

__all__ = ["engine", "session_scope", "spend", "q"]


def q(sql: str, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).mappings().all()


def spend(since=None) -> dict:
    """LLM spend recorded in llm_calls (test DB + live DB), total and by purpose."""
    out = {"test_db_usd": 0.0, "live_db_usd": 0.0, "by_purpose": {}}
    where = "WHERE created_at >= :since" if since else ""
    for label, url in (("test_db_usd", os.environ["DATABASE_URL"]), ("live_db_usd", os.environ.get("LIVE_DATABASE_URL"))):
        if not url:
            continue
        from sqlalchemy import create_engine
        eng = create_engine(url)
        with eng.connect() as c:
            rows = c.execute(text(f"SELECT purpose, coalesce(sum(cost_usd),0) AS c FROM llm_calls {where} "
                                  "GROUP BY purpose"), {"since": since} if since else {}).all()
        eng.dispose()
        for purpose, cost in rows:
            out[label] += float(cost or Decimal(0))
            out["by_purpose"][purpose] = out["by_purpose"].get(purpose, 0.0) + float(cost or 0)
    out["total_usd"] = round(out["test_db_usd"] + out["live_db_usd"], 4)
    return out
