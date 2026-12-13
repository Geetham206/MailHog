"""Ambient DB session for adapters whose contracted signatures carry no `db` argument (tracker, notifier).

`TrackerAdapter.create/update/get` and `Notifier.notify` (CONTRACTS §5.2) take no session. Writing in a
separate transaction would commit a notification or ticket even when the caller rolls back, and could
wait on rows the caller has locked. So the S3 adapters resolve their session in this order:

1. an explicit `db=` keyword (additive, used by S3 code and by the S1/S2 callers updated in S3);
2. the session bound with `use_session(db)` on the current thread / context;
3. a fresh `session_scope()` (own transaction) as the last resort.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy.orm import Session

from resolve.core.db import session_scope

_bound: ContextVar[Session | None] = ContextVar("resolve_bound_session", default=None)


@contextmanager
def use_session(db: Session) -> Iterator[Session]:
    token = _bound.set(db)
    try:
        yield db
    finally:
        _bound.reset(token)


@contextmanager
def resolve_session(db: Session | None = None) -> Iterator[Session]:
    """Yield the caller's session (no commit) or a new transactional scope."""
    if db is not None:
        yield db
        return
    bound = _bound.get()
    if bound is not None:
        yield bound
        return
    with session_scope() as own:
        yield own
