"""Integration protocols (CONTRACTS §5.2). Session 1 defines all; S2/S3 implement the later ones."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel

from resolve.core.enums import Env


class LogRecord(BaseModel):
    ts: datetime
    level: str
    service: str
    event: str
    msg: str
    fields: dict


@runtime_checkable
class LogsAdapter(Protocol):
    def search(self, query: str, *, service: str | None = None, start: datetime | None = None,
               end: datetime | None = None, level: str | None = None, limit: int = 100) -> list[LogRecord]: ...


@runtime_checkable
class AppApiAdapter(Protocol):
    def call(self, method: Literal["GET"], path: str, params: dict | None = None, *, env: Env = Env.staging) -> dict:
        """GET only for the agent. Production base URL is not configured: env=production raises."""
        ...


@runtime_checkable
class SqlAdapter(Protocol):
    def query(self, sql: str, *, unmasked: bool = False, limit: int = 200) -> dict:
        """{columns, rows, truncated}. Single SELECT/WITH only, statement_timeout 5s, collectpro_ro role.
        unmasked=False → only masked views / non-PII tables are allowed."""
        ...


@runtime_checkable
class ConfigAdapter(Protocol):
    def read(self, key: str, scope: str, *, env: Env = Env.staging) -> dict: ...

    def apply(self, key: str, scope: str, value: Any, *, env: Env, approval_group_id: UUID) -> dict:
        """env=production → ProductionWriteForbidden. Requires an approved group (checked here too)."""
        ...


@runtime_checkable
class CodeRepoAdapter(Protocol):  # S2 implements
    def search(self, pattern: str, *, path_glob: str | None = None, max_hits: int = 50) -> list[dict]: ...

    def read_file(self, path: str, start: int = 1, end: int | None = None) -> str: ...

    def log(self, path: str | None = None, n: int = 20) -> list[dict]: ...

    def blame(self, path: str, start: int, end: int) -> list[dict]: ...


@runtime_checkable
class WorkspaceAdapter(Protocol):  # S2
    def create(self, case_id: UUID, attempt_no: int) -> Workspace: ...


@runtime_checkable
class TestRunnerAdapter(Protocol):  # S2
    def run(self, workspace_path: str, *, selection: str | None = None, include_acceptance: bool = True) -> TestReport:
        ...


@runtime_checkable
class GitHostAdapter(Protocol):  # S2
    def open_pull_request(self, *, branch: str, title: str, body: str) -> dict:  # {number, url}
        ...

    def get_pull_request(self, number: int) -> dict:  # {number, url, state: open|closed, merged, merged_at}
        ...

    # No merge method exists, by design.


@runtime_checkable
class TrackerAdapter(Protocol):  # S3
    # Implementations also accept an optional keyword `db` (the caller's Session) — S3 additive.
    def create(self, ticket: dict) -> str: ...

    def update(self, key: str, **fields) -> None: ...

    def get(self, key) -> dict: ...


@runtime_checkable
class Notifier(Protocol):  # S3
    # Implementations also accept an optional keyword `db` (the caller's Session) — S3 additive.
    def notify(self, user_id: UUID, title: str, body: str, *, case_id=None, email: bool = False) -> None: ...


# Forward-declared result types implemented by S2 (kept as Any-typed placeholders here).
Workspace = Any
TestReport = Any
