"""Layer 4 — failure injection.

- SIGKILL a worker mid-agent_turn → the job resumes from its checkpoint, no duplicate side effects.
- Ticket / PR / notification idempotency on retry.
- Gitea stopped → the fix attempt records an infrastructure error and the agent escalates.
- Postgres restart → the live worker and API reconnect.
- LLM 429/overload → SDK retries, then job retry, then dead-letter → job_dead escalation.
- Test runner timeout → classified as infrastructure.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import anthropic
import docker
import httpx
import pytest
from sqlalchemy import create_engine, func, select, text, update

from resolve.agent import registry
from resolve.core import jobs, llm
from resolve.core.db import SessionLocal
from resolve.core.models import Case, CaseWatcher, Escalation, FixAttempt, Hypothesis, Job, Message, ToolCall, User
from tests.fake_llm import FakeLLM, install, text as ftext, tool_use

pytestmark = [pytest.mark.docker, pytest.mark.slow]


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture
def requester(db):
    return db.execute(select(User).where(User.email == "requester@resolve.local")).scalar_one()


@pytest.fixture
def make_case(db, requester):
    def _make(status="new", type="undetermined", body="The collection dashboard is showing incorrect numbers."):
        c = Case(title=body[:80], requester_id=requester.id, status=status, type=type)
        db.add(c)
        db.flush()
        db.add(CaseWatcher(case_id=c.id, user_id=requester.id))
        db.add(Message(case_id=c.id, author_type="user", author_id=requester.id, body=body))
        db.commit()
        return c
    return _make


def _docker():
    return docker.from_env()


def _wait_healthy(name: str, timeout=180):
    c = _docker().containers.get(name)
    deadline = time.time() + timeout
    while time.time() < deadline:
        c.reload()
        health = (c.attrs.get("State", {}).get("Health") or {}).get("Status")
        if c.status == "running" and health in (None, "healthy"):
            return
        time.sleep(2)
    raise TimeoutError(f"{name} not healthy")


# ------------------------------------------------------------------ 1. kill the worker mid-turn
def test_worker_killed_mid_turn_resumes_without_duplicates(db, make_case):
    case = make_case()
    jid = jobs.enqueue(db, "agent_turn", case_id=case.id, payload={"trigger": "message"},
                       idempotency_key=f"kill-{uuid.uuid4()}")
    db.commit()
    env = {**os.environ, "PYTHONPATH": "/src/backend:/src"}
    p = subprocess.Popen([sys.executable, "-m", "tests.resilience.fake_worker", str(jid), "first"], cwd="/src",
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.time() + 120
    out = []
    while time.time() < deadline:
        line = p.stdout.readline()
        out.append(line)
        if "HANG" in line:
            break
        if p.poll() is not None:
            break
    assert any("HANG" in line for line in out), "".join(out)[-3000:]
    p.send_signal(signal.SIGKILL)  # hard crash: no cleanup, no lease release
    p.wait(10)

    db.expire_all()
    job = db.get(Job, jid)
    assert job.status == "running" and job.checkpoint and job.checkpoint["step"] == 1
    posted = lambda: db.execute(select(func.count()).select_from(Message).where(  # noqa: E731
        Message.case_id == case.id, Message.body.like("Interim update%"))).scalar()
    assert posted() == 1
    # Lease still held → a second worker cannot take it yet.
    r = subprocess.run([sys.executable, "-m", "tests.resilience.fake_worker", str(jid), "second"], cwd="/src",
                       env=env, capture_output=True, text=True, timeout=120)
    assert "NOT_CLAIMABLE" in r.stdout
    # Lease expiry (5 min in production; fast-forwarded here) → reclaimed, resumed from the checkpoint.
    db.execute(update(Job).where(Job.id == jid).values(locked_until=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    r = subprocess.run([sys.executable, "-m", "tests.resilience.fake_worker", str(jid), "second"], cwd="/src",
                       env=env, capture_output=True, text=True, timeout=180)
    assert "DONE" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]
    db.expire_all()
    job = db.get(Job, jid)
    assert job.status == "succeeded" and job.attempts == 2
    assert posted() == 1                                       # progress message not re-posted
    n_fact = db.execute(select(func.count()).select_from(ToolCall).where(
        ToolCall.case_id == case.id, ToolCall.tool_name == "record_fact")).scalar()
    assert n_fact == 1                                         # tool not re-executed
    final = db.execute(select(Message).where(Message.case_id == case.id, Message.author_type == "agent")
                       .order_by(Message.created_at.desc())).scalars().first()
    assert final.body == "Finished after the restart."
    # the advisory case lock held by the killed process was released by Postgres
    with db.bind.connect() as c:
        got = c.execute(text("SELECT pg_try_advisory_lock(7002, hashtext(:k))"), {"k": str(case.id)}).scalar()
        c.execute(text("SELECT pg_advisory_unlock(7002, hashtext(:k))"), {"k": str(case.id)})
    assert got is True


# ------------------------------------------------------------------ 2. idempotency of external writes
def test_pull_request_open_is_idempotent_per_branch():
    from resolve.integrations.git_host import GiteaGitHost
    from resolve.integrations.gitutil import read_token
    s_url = os.environ["GITEA_URL"].rstrip("/") + "/api/v1"
    owner, repo = os.environ["GITEA_REPO"].split("/")
    branch = f"resolve/resilience-{uuid.uuid4().hex[:8]}"
    h = {"Authorization": f"token {read_token()}"}
    r = httpx.post(f"{s_url}/repos/{owner}/{repo}/contents/RESILIENCE_{branch[-8:]}.md", headers=h, timeout=20,
                   json={"content": "eA==", "message": "test: resilience probe", "new_branch": branch,
                         "branch": "main"})
    assert r.status_code in (200, 201), r.text
    try:
        host = GiteaGitHost()
        a = host.open_pull_request(branch=branch, title="test: idempotency probe", body="probe — will be closed")
        b = host.open_pull_request(branch=branch, title="test: idempotency probe", body="probe — will be closed")
        assert a["number"] == b["number"] and b["existing"] is True
        assert host.get_pull_request(a["number"])["merged"] is False
    finally:
        try:
            httpx.patch(f"{s_url}/repos/{owner}/{repo}/pulls/{a['number']}", headers=h, json={"state": "closed"},
                        timeout=20)
        except Exception:  # noqa: BLE001
            pass
        httpx.delete(f"{s_url}/repos/{owner}/{repo}/branches/{branch}", headers=h, timeout=20)


def test_resumed_turn_does_not_duplicate_notifications_or_approvals(db, make_case, monkeypatch):
    """A retried approval-requesting tool reuses the pending group (one set of notifications)."""
    from resolve.core.models import Approval, Notification
    from resolve.integrations.registry import get_adapters

    class Cfg:
        def read(self, key, scope, *, env="staging"):
            return {"value": "payment_reminder_v3", "found": True}

    monkeypatch.setattr(get_adapters(), "config", Cfg())
    case = make_case(status="investigating", type="config_ops", body="Customers not receiving WhatsApp messages")
    user = db.execute(select(User).where(User.email == "requester@resolve.local")).scalar_one()
    inp = {"key": "messaging.default_template", "scope": "global", "new_value": "payment_reminder_v2",
           "value_type": "string", "env": "staging", "rationale": "runbook", "business_rule_codes": [],
           "requester_update": "x"}
    for _ in range(2):
        registry.execute(case_id=case.id, job_id=None, acting_user_id=user.id, tool_use_id="t",
                         name="propose_config_change", raw_input=inp, turn=registry.TurnState())
        db.execute(update(Case).where(Case.id == case.id).values(status="investigating"))
        db.commit()
    assert db.execute(select(func.count(func.distinct(Approval.group_id))).where(
        Approval.case_id == case.id)).scalar() == 1
    ops = db.execute(select(func.count()).select_from(Notification).where(
        Notification.case_id == case.id, Notification.channel == "in_app",
        Notification.title.like("Approval needed%"))).scalar()
    n_ops = db.execute(select(func.count()).select_from(User).where(User.role == "ops_manager",
                                                                     User.is_active.is_(True))).scalar()
    assert ops == n_ops


# ------------------------------------------------------------------ 3. Gitea down → escalate
@pytest.fixture
def gitea_stopped():
    c = _docker().containers.get("resolve-gitea-1")
    c.stop(timeout=10)
    try:
        yield
    finally:
        c.start()
        _wait_healthy("resolve-gitea-1")


def test_gitea_down_fix_attempt_errors_and_agent_escalates(db, make_case, monkeypatch, tmp_path, gitea_stopped):
    monkeypatch.setenv("WORKSPACES_DIR", str(tmp_path))
    from resolve.core.settings import get_settings
    get_settings.cache_clear()
    from resolve.integrations import code_repo
    monkeypatch.setattr(code_repo, "_last_fetch", 0.0)
    try:
        case = make_case(status="investigating", type="bug")
        h = Hypothesis(case_id=case.id, statement="UTC bucketing", status="supported", confidence=0.8)
        db.add(h)
        db.commit()
        fake = install(monkeypatch, FakeLLM([
            [tool_use("start_fix_attempt", {"hypothesis_ids": [str(h.id)], "plan": "IST bucketing + repro"})],
            lambda call: [tool_use("escalate", {
                "to_role": "eng_lead", "summary": "Git host unavailable; investigation complete, fix blocked.",
                "recommended_next_step": "Restore Gitea, then re-run the fix.", "suspected_area": "infrastructure",
                "suggested_owner": None, "requester_message": None})]
            if "git_host_unavailable" in str(call.messages[-1]) or "infrastructure" in str(call.messages)
            else [ftext("unexpected: no infrastructure error seen")],
        ]))
        from resolve.agent.orchestrator import run_agent_turn
        jid = jobs.enqueue(db, "agent_turn", case_id=case.id, payload={"trigger": "message"},
                           idempotency_key=f"gitea-{uuid.uuid4()}")
        db.commit()
        job = db.get(Job, jid)
        db.expunge(job)
        run_agent_turn(jobs.JobContext(job, "resilience"))
        db.expire_all()
        fa = db.execute(select(FixAttempt).where(FixAttempt.case_id == case.id)).scalar_one()
        assert fa.result == "error" and fa.failure_analysis.startswith("infrastructure:")
        assert db.get(Case, case.id).status == "escalated"
        esc = db.execute(select(Escalation).where(Escalation.case_id == case.id)).scalar_one()
        assert esc.to_role == "eng_lead"
        assert len(fake.calls) == 2
    finally:
        get_settings.cache_clear()


# ------------------------------------------------------------------ 4. Postgres restart → reconnect
def test_postgres_restart_worker_and_api_reconnect():
    live = create_engine(os.environ["LIVE_DATABASE_URL"], pool_pre_ping=True)
    pg = _docker().containers.get("resolve-postgres-1")
    restarted_at = datetime.now(UTC)
    pg.restart(timeout=20)
    _wait_healthy("resolve-postgres-1")
    # API: health + an authenticated DB-backed request
    deadline = time.time() + 60
    while True:
        try:
            r = httpx.post("http://api:8000/api/auth/login", timeout=10,
                           json={"email": "admin@resolve.local", "password": os.environ["SEED_USER_PASSWORD"]})
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            pass
        assert time.time() < deadline, "API did not recover after the Postgres restart"
        time.sleep(2)
    me = httpx.get("http://api:8000/api/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"},
                   timeout=10)
    assert me.status_code == 200
    # Worker: a periodic job created after the restart succeeds (scheduler tick every SCHEDULER_TICK_SECONDS)
    tick = int(os.environ.get("SCHEDULER_TICK_SECONDS", "60"))
    deadline = time.time() + tick * 3 + 60
    while time.time() < deadline:
        with live.connect() as c:
            n = c.execute(text("SELECT count(*) FROM jobs WHERE type='scheduler_tick' AND status='succeeded' "
                               "AND updated_at > :t"), {"t": restarted_at}).scalar()
        if n:
            break
        time.sleep(5)
    assert n, "worker did not run a job after the Postgres restart"
    worker = _docker().containers.get("resolve-worker-1")
    worker.reload()
    assert worker.status == "running"
    live.dispose()


# ------------------------------------------------------------------ 5. LLM 429 / overload
def test_sdk_retries_429_before_giving_up():
    calls = {"n": 0}

    import httpx2  # anthropic 1.x is built on httpx2

    def handler(request):
        calls["n"] += 1
        return httpx2.Response(429, headers={"retry-after": "0"},
                              json={"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}})

    client = anthropic.Anthropic(api_key="test", max_retries=3, base_url="http://mock.invalid",
                                 http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)))
    with pytest.raises(anthropic.RateLimitError):
        client.messages.create(model="claude-opus-5-5", max_tokens=10, messages=[{"role": "user", "content": "x"}])
    assert calls["n"] == 4  # 1 + 3 SDK retries (llm.get_client uses max_retries=3)


def test_llm_overload_retries_then_dead_letters_to_escalation(db, make_case, monkeypatch):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    overloaded = anthropic.InternalServerError("overloaded", response=httpx.Response(529, request=req), body=None)

    class Boom:
        class beta:  # noqa: N801
            class messages:  # noqa: N801
                @staticmethod
                def stream(**kw):
                    raise overloaded

    monkeypatch.setattr(llm, "get_client", lambda: Boom)
    import resolve.worker.handlers.agent as agent_handlers  # registers agent_turn / job_dead
    case = make_case()
    jid = jobs.enqueue(db, "agent_turn", case_id=case.id, payload={"trigger": "message"}, max_attempts=2,
                       idempotency_key=f"overload-{uuid.uuid4()}")
    db.commit()

    def run_once():
        db.execute(update(Job).where(Job.id == jid).values(status="queued", run_at=datetime.now(UTC)))
        db.execute(update(Job).where(Job.id == jid).values(locked_by="r", locked_until=datetime.now(UTC) +
                                                           timedelta(minutes=5), status="running",
                                                           attempts=Job.attempts + 1))
        db.commit()
        job = db.get(Job, jid)
        db.refresh(job)
        db.expunge(job)
        jobs.run_job(job, "resilience")

    run_once()
    db.expire_all()
    j = db.get(Job, jid)
    assert j.status == "failed" and "529" in j.last_error and j.run_at > datetime.now(UTC)
    run_once()
    db.expire_all()
    assert db.get(Job, jid).status == "dead"
    dead = db.execute(select(Job).where(Job.idempotency_key == f"job_dead:{jid}")).scalar_one()
    errors = db.execute(text("SELECT count(*) FROM llm_calls WHERE case_id=:c AND status='error'"),
                        {"c": case.id}).scalar()
    assert errors == 2
    db.expunge(dead)
    agent_handlers.job_dead(jobs.JobContext(dead, "resilience"))
    db.expire_all()
    esc = db.execute(select(Escalation).where(Escalation.case_id == case.id)).scalar_one()
    assert esc.to_role == "eng_lead" and "529" in str(esc.report)
    assert db.get(Case, case.id).status == "escalated"
    apology = db.execute(select(Message).where(Message.case_id == case.id, Message.author_type != "user")
                         .order_by(Message.created_at.desc())).scalars().first()
    assert "technical problem" in apology.body


# ------------------------------------------------------------------ 6. test runner timeout
def test_test_runner_timeout_is_infrastructure(monkeypatch):
    ws_root = Path("/workspaces")
    if not ws_root.exists():
        pytest.skip("resolve_workspaces volume not mounted at /workspaces")
    sub = ws_root / "_resilience" / uuid.uuid4().hex[:8]
    (sub / "tests").mkdir(parents=True)
    (sub / "tests" / "test_slow.py").write_text("import time\n\ndef test_slow():\n    time.sleep(120)\n")
    from resolve.core.settings import get_settings
    monkeypatch.setattr(get_settings(), "test_runner_timeout_s", 8)
    monkeypatch.setattr(get_settings(), "workspaces_dir", "/workspaces")
    from resolve.agent.tools.repro_fix import triage
    from resolve.integrations.test_runner import DockerTestRunner
    started = time.monotonic()
    report = DockerTestRunner().run(str(sub), include_acceptance=False)
    assert time.monotonic() - started < 60
    assert report.infrastructure_error and "timed out" in report.infrastructure_error
    assert not report.ok
    assert triage(report, set())[0] == "infrastructure"
    leftovers = _docker().containers.list(all=True, filters={"label": f"resolve.workspace=_resilience/{sub.name}"})
    assert leftovers == []


def test_test_runner_reports_real_failures_not_infrastructure(monkeypatch):
    ws_root = Path("/workspaces")
    if not ws_root.exists():
        pytest.skip("resolve_workspaces volume not mounted at /workspaces")
    sub = ws_root / "_resilience" / uuid.uuid4().hex[:8]
    (sub / "tests").mkdir(parents=True)
    (sub / "tests" / "test_x.py").write_text("def test_ok():\n    assert True\n\ndef test_bad():\n    assert 1 == 2\n")
    from resolve.core.settings import get_settings
    monkeypatch.setattr(get_settings(), "workspaces_dir", "/workspaces")
    from resolve.integrations.test_runner import DockerTestRunner
    report = DockerTestRunner().run(str(sub), include_acceptance=False)
    assert report.infrastructure_error is None, report.raw_tail
    assert report.passed == 1 and report.failed == 1
