"""Create (or recreate) the isolated test database `resolve_test`: extensions, migrations, seed users,
business rules and knowledge. Run inside the resolve-tests image:  python -m tests.setup_test_db [--keep]
"""

from __future__ import annotations

import os
import sys

import psycopg

ADMIN_DSN = os.environ.get("PG_ADMIN_DSN", "postgresql://postgres:postgres@postgres:5432/postgres")
TEST_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://resolve:resolve@postgres:5432/resolve_test")


def main() -> int:
    keep = "--keep" in sys.argv
    with psycopg.connect(ADMIN_DSN, autocommit=True) as c:
        exists = c.execute("SELECT 1 FROM pg_database WHERE datname='resolve_test'").fetchone()
        if exists and keep:
            print("resolve_test exists; keeping it")
            return 0
        c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='resolve_test' "
                  "AND pid <> pg_backend_pid()")
        c.execute("DROP DATABASE IF EXISTS resolve_test")
        c.execute("CREATE DATABASE resolve_test OWNER resolve")
    with psycopg.connect(ADMIN_DSN.rsplit("/", 1)[0] + "/resolve_test", autocommit=True) as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        c.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
        c.execute("GRANT ALL ON SCHEMA public TO resolve")
        c.execute("ALTER SCHEMA public OWNER TO resolve")

    os.environ["DATABASE_URL"] = TEST_URL
    from resolve.seed.run_bootstrap import run_migrations, seed_knowledge
    from resolve.seed.seed_users import seed_users
    from resolve.core.db import session_scope

    run_migrations()
    with session_scope() as db:
        seed_users(db)
    print("knowledge:", seed_knowledge())
    print("resolve_test ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
