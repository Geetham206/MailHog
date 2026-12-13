"""Container entrypoint: create schema, seed on first start (DB empty), seed logs, serve on 8100."""

from __future__ import annotations

import os

import uvicorn

from collectpro import logging as applog
from collectpro.db import get_engine, get_session, init_db, wait_for_db
from collectpro.models import Payment


def prepare() -> None:
    engine = get_engine()
    wait_for_db(engine)
    init_db(engine)
    session = get_session()
    try:
        if session.query(Payment.id).first() is None:
            from seed.seed_db import seed

            seed(session)
            session.commit()
            print("collectpro: database seeded", flush=True)
        if not applog.log_path().exists() or applog.log_path().stat().st_size == 0:
            from seed.generate_logs import generate

            n = generate(session, applog.log_path())
            print(f"collectpro: wrote {n} historical log lines", flush=True)
    finally:
        session.close()
    applog.info("api", "app.started", "CollectPro started", env=os.environ.get("COLLECTPRO_ENV", "staging"))


if __name__ == "__main__":
    prepare()
    uvicorn.run("collectpro.api:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8100")), log_level="warning")
