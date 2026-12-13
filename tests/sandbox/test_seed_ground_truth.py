"""Layer 1 — seeded CollectPro data matches sandbox/GROUND_TRUTH.md, and the ground truth stays hidden."""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text

IST_DAY = "(created_at AT TIME ZONE 'Asia/Kolkata')::date"
UTC_DAY = "(created_at AT TIME ZONE 'UTC')::date"


@pytest.fixture(scope="module")
def cp():
    eng = create_engine(os.environ["COLLECTPRO_DATABASE_URL"])
    with eng.connect() as c:
        yield c
    eng.dispose()


@pytest.fixture(scope="module")
def platform_db():
    eng = create_engine(os.environ["LIVE_DATABASE_URL"])
    with eng.connect() as c:
        yield c
    eng.dispose()


def _sum(cp, where: str, **params) -> tuple[Decimal, int]:
    row = cp.execute(text(f"SELECT coalesce(sum(amount),0), count(*) FROM payments WHERE {where}"), params).one()
    return Decimal(row[0]), row[1]


def test_2026_11_30_discrepancy_is_timezone_only(cp):
    d = date(2026, 11, 30)
    correct = _sum(cp, f"status='SUCCESS' AND {IST_DAY} = :d", d=d)
    dashboard = _sum(cp, f"status <> 'PENDING' AND {UTC_DAY} = :d", d=d)
    assert correct == (Decimal("1678150.00"), 148)
    assert dashboard == (Decimal("1442300.00"), 115)
    # no reversals around the example date → the gap is caused only by the UTC bucketing
    rev = cp.execute(text(f"SELECT count(*) FROM payments WHERE status='REVERSED' AND {IST_DAY} "
                          "BETWEEN '2026-11-29' AND '2026-12-01'")).scalar()
    assert rev == 0
    # the 33 early-IST NACH payments (00:00–05:30 IST) are what is missing
    early = _sum(cp, f"status='SUCCESS' AND {IST_DAY} = :d AND "
                     "(created_at AT TIME ZONE 'Asia/Kolkata')::time < '05:30'", d=d)
    assert early == (Decimal("235850.00"), 33)


def test_live_dashboard_shows_the_buggy_figure():
    r = httpx.get(f"{os.environ['COLLECTPRO_BASE_URL']}/dashboard/collections", params={"date": "2026-11-30"},
                  timeout=15)
    r.raise_for_status()
    body = r.json()
    assert body["collected_amount"] == pytest.approx(1442300.00)
    assert body["payment_count"] == 115


def test_reversals_exist_on_other_dates(cp):
    days = {r[0].isoformat() for r in cp.execute(text(
        f"SELECT DISTINCT {IST_DAY} FROM payments WHERE status='REVERSED'"))}
    assert days == {"2026-11-20", "2026-11-27", "2026-12-02", "2026-12-08"}


def test_calling_policy_windows(cp):
    rows = {(r.name, r.env): r.window_end.strftime("%H:%M") for r in cp.execute(text(
        "SELECT t.name, cp.env, cp.window_end FROM calling_policy cp JOIN teams t ON t.id=cp.team_id"))}
    # The demo may have applied the West-2 config fix on staging; the production row is never touched.
    assert rows[("West-2", "production")] == "18:00"
    assert rows[("North", "staging")] == "19:00"
    assert rows[("North", "production")] == "19:00"


def test_seeded_west2_staging_window_is_1800_after_demo_reset():
    """`demo reset` restores staging config; the seeded value comes from the seed script."""
    src = Path("/src/sandbox/collectpro/seed/seed_db.py").read_text(encoding="utf-8")
    assert "time(18, 0)" in src or "18:00" in src


def test_whatsapp_template_v3_rejected(cp):
    status = dict(cp.execute(text("SELECT name, status FROM wa_templates")).all())
    assert status["payment_reminder_v3"] == "REJECTED"
    assert status["payment_reminder_v2"] == "APPROVED"


def test_dup_pay_pairs_have_distinct_gateway_refs(cp):
    pairs = cp.execute(text("""
        SELECT a.id, b.id, a.gateway_ref, b.gateway_ref, {d}
        FROM payments a JOIN payments b
          ON a.account_id = b.account_id AND a.amount = b.amount AND a.id < b.id
         AND b.created_at > a.created_at AND b.created_at - a.created_at <= interval '2 minutes'
        WHERE a.status='SUCCESS' AND b.status='SUCCESS'
    """.format(d="(a.created_at AT TIME ZONE 'Asia/Kolkata')::date"))).all()
    assert len(pairs) == 7
    assert all(p[2] != p[3] for p in pairs)
    assert {p[4].isoformat() for p in pairs} == {
        "2026-11-16", "2026-11-22", "2026-11-28", "2026-12-03", "2026-12-05", "2026-12-09", "2026-12-11"}


def test_agent_productivity_distribution(cp):
    talk, acw, idle = cp.execute(text(
        "SELECT sum(talk_secs), sum(acw_secs), sum(idle_secs) FROM agent_activity")).one()
    logged = (talk + acw + idle) / 0.92  # breaks (8% of logged time) are not stored
    assert acw / logged == pytest.approx(0.30, abs=0.02)
    assert idle / logged == pytest.approx(0.18, abs=0.02)


def test_ground_truth_absent_from_gitea_repo():
    token = Path(os.environ["GITEA_TOKEN_FILE"]).read_text().strip()
    base = f"{os.environ['GITEA_URL']}/api/v1/repos/{os.environ['GITEA_REPO']}"
    h = {"Authorization": f"token {token}"}
    assert httpx.get(f"{base}/contents/GROUND_TRUTH.md", headers=h, timeout=20).status_code == 404
    tree = httpx.get(f"{base}/git/trees/main", params={"recursive": "true", "per_page": 1000}, headers=h,
                     timeout=20).json()
    paths = [e["path"] for e in tree["tree"]]
    assert paths, "empty tree"
    assert not [p for p in paths if "GROUND_TRUTH" in p.upper() or "acceptance" in p.lower()]


def test_ground_truth_absent_from_knowledge(platform_db):
    n = platform_db.execute(text(
        "SELECT count(*) FROM knowledge_items WHERE source ILIKE '%GROUND_TRUTH%' "
        "OR content ILIKE '%Ground Truth (evaluation only)%' OR content ILIKE '%never ingest into knowledge%'"
    )).scalar()
    assert n == 0


def test_agent_read_tools_cannot_reach_acceptance_source(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACES_DIR", str(tmp_path))
    from resolve.core.settings import get_settings
    get_settings.cache_clear()
    try:
        from resolve.integrations.code_repo import GitCodeRepoAdapter, PathOutsideRepo
        repo = GitCodeRepoAdapter()
        assert repo.search("test_daily_collections_net_of_reversals") == []
        assert repo.search("Ground Truth") == []
        for bad in ("../acceptance/test_finance_dashboard.py", "/acceptance/conftest.py",
                    "../../src/sandbox/GROUND_TRUTH.md"):
            with pytest.raises(PathOutsideRepo):
                repo.read_file(bad)
        files = repo.list_files() if hasattr(repo, "list_files") else []
        assert not [f for f in (files or []) if "acceptance" in str(f).lower()]
    finally:
        get_settings.cache_clear()


def test_worker_and_api_images_have_no_acceptance_or_ground_truth():
    import docker
    client = docker.from_env()
    for svc in ("resolve-worker-1", "resolve-api-1"):
        c = client.containers.get(svc)
        rc, out = c.exec_run(["sh", "-c", "ls /acceptance 2>/dev/null; find / -name GROUND_TRUTH.md "
                                          "-not -path '/proc/*' 2>/dev/null"])
        assert out.decode().strip() == "", f"{svc}: {out.decode()}"


def test_collectpro_log_accepts_explicit_request_id(tmp_path, monkeypatch):
    """Regression (TF-1): the access-log middleware passes request_id explicitly."""
    import importlib
    import json
    import sys
    sys.path.insert(0, "/src/sandbox/collectpro")
    try:
        monkeypatch.setenv("COLLECTPRO_LOG_DIR", str(tmp_path))
        applog = importlib.import_module("collectpro.logging")
        applog.log("INFO", "api", "http.request", "GET /x 200", request_id="req-abc", status=200)
        rec = json.loads((tmp_path / "app.jsonl").read_text().splitlines()[-1])
        assert rec["request_id"] == "req-abc" and rec["status"] == 200
    finally:
        sys.path.remove("/src/sandbox/collectpro")
        sys.modules.pop("collectpro.logging", None)
        sys.modules.pop("collectpro", None)
