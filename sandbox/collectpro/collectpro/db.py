"""Engine/session helpers and schema setup (tables, masked view, read-only grants on Postgres)."""

from __future__ import annotations

import os
import time

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from collectpro.models import Base


def database_url() -> str:
    return os.environ.get("COLLECTPRO_DATABASE_URL", "sqlite:///./collectpro.db")


def make_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    kwargs = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
    return create_engine(url, **kwargs)


_engine: Engine | None = None
_Session: sessionmaker | None = None


def get_engine() -> Engine:
    global _engine, _Session
    if _engine is None:
        _engine = make_engine()
        _Session = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def get_session() -> Session:
    get_engine()
    return _Session()


def wait_for_db(engine: Engine, attempts: int = 60) -> None:
    for i in range(attempts):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(1)


MASKED_VIEW_SQL = """
CREATE OR REPLACE VIEW v_customers AS
SELECT id, name, 'XXXXXX' || right(phone, 4) AS phone, region, timezone
FROM customers
"""

GRANTS_SQL = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'collectpro_ro') THEN
    GRANT USAGE ON SCHEMA public TO collectpro_ro;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO collectpro_ro;
    REVOKE ALL ON customers FROM collectpro_ro;
    GRANT SELECT ON v_customers TO collectpro_ro;
  END IF;
END
$$;
"""


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text(MASKED_VIEW_SQL))
            conn.execute(text(GRANTS_SQL))
