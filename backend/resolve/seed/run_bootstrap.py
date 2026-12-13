"""One-shot bootstrap (compose service `bootstrap`). Idempotent; safe to re-run on every `up`.

migrations → users → business rules + knowledge ingest → Gitea bootstrap.
(CollectPro seeds its own DB on first start.)
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from resolve.core import audit
from resolve.core.db import engine, session_scope
from resolve.core.enums import AuthorType
from resolve.core.logging import configure_logging, get_logger
from resolve.core.settings import get_settings

log = get_logger("resolve.bootstrap")
BACKEND_DIR = Path(__file__).resolve().parents[2]


def wait_for_db(timeout_s: int = 120) -> None:
    deadline = time.time() + timeout_s
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception:
            if time.time() > deadline:
                raise
            time.sleep(2)


def run_migrations() -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(cfg, "head")


def seed_knowledge() -> dict:
    from resolve.knowledge.business_rules import load_business_rules
    from resolve.knowledge.ingest import ingest_dir

    root = Path(get_settings().knowledge_dir)
    with session_scope() as db:
        codes = load_business_rules(db, root / "business_rules.yaml")
        ids = ingest_dir(db, root)
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="knowledge.ingested",
                     payload={"source": "bootstrap", "business_rules": codes, "documents": len(ids)})
    return {"business_rules": len(codes), "documents": len(ids)}


def main() -> int:
    configure_logging()
    wait_for_db()
    log.info("bootstrap: migrations")
    run_migrations()

    from resolve.seed.seed_users import seed_users

    with session_scope() as db:
        created = seed_users(db)
    log.info("bootstrap: users", extra={"users_created": created})

    log.info("bootstrap: knowledge", extra=seed_knowledge())

    from resolve.seed.bootstrap_gitea import bootstrap_gitea

    log.info("bootstrap: gitea", extra=bootstrap_gitea())
    log.info("bootstrap complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
