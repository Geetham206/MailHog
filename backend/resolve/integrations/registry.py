"""Adapter registry (extension point). Later sessions fill their slots in this file."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from resolve.integrations.base import (
    AppApiAdapter,
    CodeRepoAdapter,
    ConfigAdapter,
    GitHostAdapter,
    LogsAdapter,
    Notifier,
    SqlAdapter,
    TestRunnerAdapter,
    TrackerAdapter,
    WorkspaceAdapter,
)


@dataclass
class Adapters:
    logs: LogsAdapter
    app_api: AppApiAdapter
    sql: SqlAdapter
    config: ConfigAdapter
    code_repo: CodeRepoAdapter | None = None  # S2
    workspace: WorkspaceAdapter | None = None  # S2
    test_runner: TestRunnerAdapter | None = None  # S2
    git_host: GitHostAdapter | None = None  # S2
    tracker: TrackerAdapter | None = None  # S3
    notifier: Notifier | None = None  # S3


@lru_cache(maxsize=1)
def get_adapters() -> Adapters:
    from resolve.integrations.collectpro_api import CollectProApiAdapter
    from resolve.integrations.collectpro_config import CollectProConfigAdapter
    from resolve.integrations.collectpro_logs import CollectProLogsAdapter
    from resolve.integrations.collectpro_sql import CollectProSqlAdapter

    return Adapters(
        logs=CollectProLogsAdapter(),
        app_api=CollectProApiAdapter(),
        sql=CollectProSqlAdapter(),
        config=CollectProConfigAdapter(),
        # S2: code_repo=..., workspace=..., test_runner=..., git_host=...
        # S3: tracker=..., notifier=...
    )
