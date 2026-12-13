"""Read-only SQL adapter for the CollectPro DB (role collectpro_ro).

Guards (defence in depth on top of the read-only DB role):
- exactly one statement, which must be SELECT or WITH … SELECT (parsed with sqlglot);
- no DML/DDL/command nodes anywhere in the tree; no SELECT … INTO; no locking clauses;
- masked mode (default) rejects any reference to the `customers` table (use `v_customers`);
- `SET LOCAL statement_timeout = '5s'`, read-only transaction, row limit (fetch limit+1 → truncated).
"""

from __future__ import annotations

import datetime as dt
import decimal
import uuid
from typing import Any

import sqlglot
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlglot import exp

from resolve.core.settings import get_settings

PII_TABLES = {"customers"}
MAX_LIMIT = 1000
STATEMENT_TIMEOUT = "5s"

_FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in ("Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable",
                 "Command", "Grant", "Into", "Lock", "Copy", "Set", "Use", "Transaction", "Commit", "Rollback")
    if hasattr(exp, name)
)


class SqlRejected(ValueError):
    pass


def validate_sql(sql: str, *, unmasked: bool = False) -> exp.Expression:
    if not sql or not sql.strip():
        raise SqlRejected("empty query")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as exc:
        raise SqlRejected(f"could not parse SQL: {exc}") from exc
    if len(statements) != 1:
        raise SqlRejected("exactly one statement is allowed (no ; chains)")
    tree = statements[0]
    root = tree.this if isinstance(tree, exp.With) else tree
    if not isinstance(tree, exp.Query) and not isinstance(root, exp.Query):
        raise SqlRejected("only SELECT / WITH … SELECT queries are allowed")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise SqlRejected(f"{type(node).__name__} is not allowed in read-only queries")
        if isinstance(node, exp.Anonymous) and str(node.name).lower().startswith(("pg_", "dblink", "lo_")):
            raise SqlRejected(f"function {node.name} is not allowed")
    if not unmasked:
        for table in tree.find_all(exp.Table):
            if table.name.lower() in PII_TABLES:
                raise SqlRejected("masked mode: query v_customers instead of customers (BR-PII-001)")
    return tree


def _jsonable(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, memoryview)):
        return "<binary>"
    return v


class CollectProSqlAdapter:
    def __init__(self, url: str | None = None, engine: Engine | None = None):
        self._url = url or get_settings().collectpro_database_url_ro
        self._engine = engine

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            self._engine = create_engine(self._url, pool_pre_ping=True, pool_size=2, max_overflow=2)
        return self._engine

    def query(self, sql: str, *, unmasked: bool = False, limit: int = 200) -> dict:
        validate_sql(sql, unmasked=unmasked)
        limit = max(1, min(int(limit), MAX_LIMIT))
        with self.engine.connect() as conn:
            trans = conn.begin()
            try:
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
                result = conn.execute(text(sql.strip().rstrip(";")))
                columns = list(result.keys())
                rows = result.fetchmany(limit + 1)
            finally:
                trans.rollback()
        truncated = len(rows) > limit
        return {
            "columns": columns,
            "rows": [[_jsonable(v) for v in row] for row in rows[:limit]],
            "truncated": truncated,
        }
