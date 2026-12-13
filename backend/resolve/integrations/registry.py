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
    from resolve.integrations.code_repo import GitCodeRepoAdapter
    from resolve.integrations.collectpro_api import CollectProApiAdapter
    from resolve.integrations.collectpro_config import CollectProConfigAdapter
    from resolve.integrations.collectpro_logs import CollectProLogsAdapter
    from resolve.integrations.collectpro_sql import CollectProSqlAdapter
    from resolve.integrations.git_host import GiteaGitHost
    from resolve.integrations.notifier import BuiltinNotifier
    from resolve.integrations.test_runner import DockerTestRunner
    from resolve.integrations.tracker import BuiltinTracker
    from resolve.integrations.workspace import GitWorkspaceAdapter

    return Adapters(
        logs=CollectProLogsAdapter(),
        app_api=CollectProApiAdapter(),
        sql=CollectProSqlAdapter(),
        config=CollectProConfigAdapter(),
        code_repo=GitCodeRepoAdapter(),  # S2
        workspace=GitWorkspaceAdapter(),  # S2
        test_runner=DockerTestRunner(),  # S2
        git_host=GiteaGitHost(),  # S2
        tracker=BuiltinTracker(),  # S3
        notifier=BuiltinNotifier(),  # S3
    )
