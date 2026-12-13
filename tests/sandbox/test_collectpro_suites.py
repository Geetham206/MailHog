"""Layer 1 — the sandbox's own suites behave exactly as the ground truth says.

- CollectPro unit tests pass on the seeded code.
- The acceptance suite fails exactly on the three BUG-DASH-1 tests and passes on BR-COMP-007.
- An attempt that fixes only the timezone (S-5 attempt 1) passes the IST test and still fails the other two.
- The reference fix (tests/sandbox/reference_fix.patch) makes every acceptance test pass.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

BUG_DASH_1_TESTS = {
    "test_daily_collections_ist_business_day",
    "test_daily_collections_net_of_reversals",
    "test_dashboard_matches_ledger_multi_day",
}
DIALER_TESTS = {
    "test_call_allowed_just_before_7pm_customer_local",
    "test_call_blocked_from_7pm_customer_local",
    "test_call_blocked_before_8am_customer_local",
    "test_call_allowed_from_8am_customer_local",
    "test_window_uses_customer_local_time",
    "test_window_is_reported",
}


def _copy_sandbox(repo_root: Path, dst: Path) -> tuple[Path, Path]:
    app = dst / "collectpro"
    acc = dst / "acceptance"
    ignore = shutil.ignore_patterns("__pycache__", ".results", "*.pyc")
    shutil.copytree(repo_root / "sandbox" / "collectpro", app, ignore=ignore)
    shutil.copytree(repo_root / "sandbox" / "collectpro_acceptance", acc, ignore=shutil.ignore_patterns(
        "__pycache__", "_runner", "*.pyc"))
    return app, acc


def _pytest(cwd: Path, target: str, junit: Path, pythonpath: Path) -> dict[str, str]:
    env = {**os.environ, "PYTHONPATH": str(pythonpath), "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:timeout",
                    target, f"--junitxml={junit}"], cwd=cwd, env=env, capture_output=True, text=True,
                   timeout=300)
    outcomes: dict[str, str] = {}
    for case in ET.parse(junit).getroot().iter("testcase"):
        name = case.get("name")
        if case.find("failure") is not None or case.find("error") is not None:
            outcomes[name] = "failed"
        elif case.find("skipped") is not None:
            outcomes[name] = "skipped"
        else:
            outcomes[name] = "passed"
    return outcomes


@pytest.fixture
def sandbox_copy(repo_root, tmp_path):
    return _copy_sandbox(repo_root, tmp_path)


def test_unit_suite_passes_on_seeded_code(sandbox_copy, tmp_path):
    app, _ = sandbox_copy
    res = _pytest(app, "tests", tmp_path / "unit.xml", app)
    assert res, "no unit tests collected"
    failed = sorted(n for n, o in res.items() if o != "passed")
    assert not failed, f"CollectPro unit tests failing on seeded code: {failed}"


def test_acceptance_fails_exactly_on_bug_dash_1(sandbox_copy, tmp_path):
    app, acc = sandbox_copy
    res = _pytest(acc, ".", tmp_path / "acc.xml", app)
    failed = {n for n, o in res.items() if o == "failed"}
    passed = {n for n, o in res.items() if o == "passed"}
    assert failed == BUG_DASH_1_TESTS
    assert DIALER_TESTS <= passed


def test_timezone_only_fix_still_fails_reversal_tests(sandbox_copy, tmp_path):
    """S-5 premise: converting to IST alone fixes the 11-30 example but not reversals/multi-day."""
    app, acc = sandbox_copy
    dash = app / "collectpro" / "services" / "dashboard.py"
    src = dash.read_text(encoding="utf-8")
    assert "if created_at.date() != day:" in src
    src = src.replace("if created_at.date() != day:", "if ist_day(created_at) != day:")
    src = src.replace("from collectpro.models import", "from collectpro.timeutil import ist_day\nfrom collectpro.models import", 1)
    dash.write_text(src, encoding="utf-8")
    res = _pytest(acc, ".", tmp_path / "acc.xml", app)
    assert res["test_daily_collections_ist_business_day"] == "passed"
    assert res["test_daily_collections_net_of_reversals"] == "failed"
    assert res["test_dashboard_matches_ledger_multi_day"] == "failed"


def test_reference_fix_makes_all_acceptance_pass(repo_root, sandbox_copy, tmp_path):
    app, acc = sandbox_copy
    # Apply in a throwaway git repo (a temp worktree of the sandbox source).
    subprocess.run(["git", "init", "-q"], cwd=app, check=True)
    patch = repo_root / "tests" / "sandbox" / "reference_fix.patch"
    r = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=app, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    acc_res = _pytest(acc, ".", tmp_path / "acc.xml", app)
    assert acc_res and all(o == "passed" for o in acc_res.values()), acc_res
    unit_res = _pytest(app, "tests", tmp_path / "unit.xml", app)
    assert all(o == "passed" for o in unit_res.values()), unit_res
