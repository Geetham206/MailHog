"""Layer 2 — integration adapters' safety guards."""

from __future__ import annotations

import inspect
import uuid
from pathlib import Path

import pytest

from resolve.core import approvals
from resolve.core.enums import Env, Role
from resolve.core.policy import ProductionWriteForbidden
from resolve.integrations import git_host as git_host_mod
from resolve.integrations.code_repo import PathOutsideRepo, safe_rel
from resolve.integrations.collectpro_api import CollectProApiAdapter
from resolve.integrations.collectpro_config import ApprovalRequired, CollectProConfigAdapter
from resolve.integrations.collectpro_sql import CollectProSqlAdapter, SqlRejected, validate_sql
from resolve.integrations.workspace import Workspace


# ------------------------------------------------------------------ SQL guard
@pytest.mark.parametrize("sql", [
    "DELETE FROM payments",
    "UPDATE payments SET amount = 0",
    "INSERT INTO teams VALUES (99, 'x')",
    "DROP TABLE payments",
    "CREATE TABLE x (id int)",
    "ALTER TABLE payments ADD COLUMN x int",
    "TRUNCATE payments",
    "SELECT 1; DELETE FROM payments",
    "SELECT 1; SELECT 2",
    "SELECT * INTO new_table FROM payments",
    "WITH d AS (DELETE FROM payments RETURNING *) SELECT * FROM d",
    "SELECT * FROM payments FOR UPDATE",
    "SELECT pg_sleep(10)",
    "GRANT SELECT ON payments TO public",
    "COPY payments TO '/tmp/x'",
    "SET statement_timeout = 0",
    "",
])
def test_sql_guard_rejects_non_select(sql):
    with pytest.raises(SqlRejected):
        validate_sql(sql, unmasked=True)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM customers",
    "SELECT c.phone FROM accounts a JOIN customers c ON c.id = a.customer_id",
    "WITH x AS (SELECT * FROM customers) SELECT * FROM x",
    "SELECT * FROM payments WHERE account_id IN (SELECT id FROM customers)",
])
def test_masked_mode_blocks_customers(sql):
    with pytest.raises(SqlRejected, match="v_customers"):
        validate_sql(sql, unmasked=False)
    validate_sql(sql, unmasked=True)  # engineer path parses fine


def test_sql_query_live_row_limit_and_masking():
    sql = CollectProSqlAdapter()
    res = sql.query("SELECT id FROM payments ORDER BY id", limit=5)
    assert len(res["rows"]) == 5 and res["truncated"] is True and res["columns"] == ["id"]
    phones = sql.query("SELECT phone FROM v_customers LIMIT 3")["rows"]
    assert all(str(p[0]).startswith("XXXXXX") for p in phones)


def test_sql_ro_role_cannot_read_customers_even_unmasked():
    """Defence in depth: the DB role itself has no SELECT on customers."""
    with pytest.raises(Exception, match="permission denied"):
        CollectProSqlAdapter().query("SELECT phone FROM customers LIMIT 1", unmasked=True)


def test_sql_limit_is_capped():
    res = CollectProSqlAdapter().query("SELECT id FROM payments", limit=10_000)
    assert len(res["rows"]) == 1000


# ------------------------------------------------------------------ config / API adapters
def test_config_apply_refuses_production():
    with pytest.raises(ProductionWriteForbidden):
        CollectProConfigAdapter().apply("messaging.default_template", "global", "payment_reminder_v2",
                                        env=Env.production, approval_group_id=uuid.uuid4())


def test_config_apply_refuses_without_approved_group(db, make_case):
    case = make_case(status="awaiting_approval")
    gid = approvals.request_approval(db, case_id=case.id, subject_type="config_change", subject_id=None,
                                     payload={}, required_roles=[Role.ops_manager])
    db.commit()
    with pytest.raises(ApprovalRequired):
        CollectProConfigAdapter().apply("messaging.default_template", "global", "x", env=Env.staging,
                                        approval_group_id=gid)
    with pytest.raises(ApprovalRequired):  # unknown group
        CollectProConfigAdapter().apply("messaging.default_template", "global", "x", env=Env.staging,
                                        approval_group_id=uuid.uuid4())


def test_config_read_staging():
    out = CollectProConfigAdapter().read("messaging.default_template", "global", env=Env.staging)
    assert out["found"] is True


def test_api_adapter_refuses_production_and_writes():
    api = CollectProApiAdapter()
    with pytest.raises(ProductionWriteForbidden):
        api.call("GET", "/health", env=Env.production)
    with pytest.raises(PermissionError):
        api.call("POST", "/health")  # type: ignore[arg-type]
    with pytest.raises(PermissionError):
        api.call("GET", "/admin/config/messaging.default_template")
    for bad in ("http://evil/x", "/../etc/passwd", "health"):
        with pytest.raises(ValueError):
            api.call("GET", bad)


def test_api_adapter_get_staging():
    out = CollectProApiAdapter().call("GET", "/dashboard/collections", {"date": "2026-11-30"})
    assert out["status"] == 200 and out["body"]["payment_count"] == 115


# ------------------------------------------------------------------ workspace + git host
@pytest.mark.parametrize("bad", ["../escape.py", "/etc/passwd", "a/../../b", ".git/config", ".git", "", "./../x"])
def test_safe_rel_blocks_traversal(bad):
    with pytest.raises(PathOutsideRepo):
        safe_rel(bad)


def test_workspace_write_confined(tmp_path):
    ws = Workspace(case_id=uuid.uuid4(), case_number=1, attempt_no=1, branch="resolve/case-1-attempt-1",
                   path=tmp_path, base_sha="0" * 40)
    ws.write_file("tests/test_x.py", "print(1)")
    assert (tmp_path / "tests" / "test_x.py").exists()
    (tmp_path.parent / "outside").mkdir(exist_ok=True)
    link = tmp_path / "link"
    link.symlink_to(tmp_path.parent / "outside", target_is_directory=True)
    with pytest.raises(PathOutsideRepo):
        ws.write_file("link/evil.py", "x")
    for bad in ("../evil.py", "/tmp/evil.py", ".git/hooks/pre-commit"):
        with pytest.raises(PathOutsideRepo):
            ws.write_file(bad, "x")


def test_workspace_push_only_resolve_branches(tmp_path):
    from resolve.integrations.gitutil import GitError
    for branch in ("main", "master", "feature/x"):
        ws = Workspace(case_id=uuid.uuid4(), case_number=1, attempt_no=1, branch=branch, path=tmp_path,
                       base_sha="0" * 40)
        with pytest.raises(GitError):
            ws.push()


def test_git_host_has_no_merge_capability():
    host_cls = git_host_mod.GiteaGitHost
    names = [n for n, _ in inspect.getmembers(host_cls) if not n.startswith("__")]
    assert not [n for n in names if "merge" in n.lower()]
    src = Path(inspect.getsourcefile(git_host_mod)).read_text()
    assert "/merge" not in src
    from resolve.integrations import base
    assert not [n for n in dir(base.GitHostAdapter) if "merge" in n.lower()]


def test_git_host_refuses_non_resolve_branch():
    with pytest.raises(git_host_mod.GitHostError):
        git_host_mod.GiteaGitHost().open_pull_request(branch="main", title="x", body="y")


def test_no_agent_tool_can_merge():
    from resolve.agent import registry
    registry.load_tools() if hasattr(registry, "load_tools") else None
    names = list(getattr(registry, "_TOOLS", {}) or getattr(registry, "TOOLS", {}))
    assert names, "tool registry empty"
    assert not [n for n in names if "merge" in n.lower() or "deploy" in n.lower()]
