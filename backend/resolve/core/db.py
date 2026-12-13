"""Database engine and session helpers (sync SQLAlchemy 2.0 + psycopg 3)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from resolve.core.settings import get_settings

engine = create_engine(
    get_settings().database_url,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=10,
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope: commit on success, rollback on error."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def psycopg_dsn(url: str | None = None) -> str:
    """Convert a SQLAlchemy URL (postgresql+psycopg://) into a plain libpq DSN."""
    url = url or get_settings().database_url
    return url.replace("postgresql+psycopg://", "postgresql://", 1)
