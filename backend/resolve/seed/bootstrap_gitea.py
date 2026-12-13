"""Bootstrap Gitea (idempotent):

1. wait for Gitea;
2. the admin user exists (created by the `gitea-init` compose service with the Gitea CLI); with it,
   create the bot user `resolve-bot`, then an access token for the bot → GITEA_TOKEN_FILE;
3. create the repo `resolve-bot/collectpro`;
4. if the repo is empty, push sandbox/collectpro (never GROUND_TRUTH.md) from a temp-dir git repo
   with a few synthetic historical commits, so `git log` / `blame` are meaningful.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from resolve.core.logging import get_logger
from resolve.core.settings import get_settings

log = get_logger(__name__)

EXCLUDE_NAMES = {"GROUND_TRUTH.md", "__pycache__", ".results", ".pytest_cache", ".ruff_cache", "logs", ".venv"}
EXCLUDE_SUFFIXES = {".db", ".pyc", ".sqlite"}
TOKEN_SCOPES = ["write:repository", "write:issue", "write:user"]

# Dashboard before the regression (used for the synthetic history).
DASHBOARD_BEFORE_REFACTOR = '''"""Collections dashboard KPIs."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from collectpro.models import Account, Agent, AgentActivity, Customer, Payment, Team
from collectpro.timeutil import ist_day_bounds_utc


def _team_id(session: Session, team: str | None) -> int | None:
    if not team:
        return None
    t = session.query(Team).filter(Team.name == team).one_or_none()
    return t.id if t else -1


def collected_for_day(session: Session, day: date, team: str | None = None) -> tuple[Decimal, int]:
    """Collected amount for an IST business day (BR-FIN-002) and the number of payments."""
    start, end = ist_day_bounds_utc(day)
    q = (
        session.query(func.coalesce(func.sum(Payment.amount), 0), func.count(Payment.id))
        .join(Account, Account.id == Payment.account_id)
        .join(Customer, Customer.id == Account.customer_id)
        .filter(Payment.status == "SUCCESS")
        .filter(Payment.created_at >= start, Payment.created_at < end)
    )
    if team:
        q = q.filter(Customer.region == team)
    total, count = q.one()
    return Decimal(str(total or 0)), int(count or 0)


def ptp_count_for_day(session: Session, day: date, team: str | None = None) -> int:
    q = session.query(func.coalesce(func.sum(AgentActivity.ptp_count), 0)).filter(AgentActivity.day == day)
    team_id = _team_id(session, team)
    if team_id is not None:
        q = q.join(Agent, Agent.id == AgentActivity.agent_id).filter(Agent.team_id == team_id)
    return int(q.scalar() or 0)


def total_outstanding(session: Session, team: str | None = None) -> Decimal:
    q = session.query(func.coalesce(func.sum(Account.outstanding), 0)).join(
        Customer, Customer.id == Account.customer_id
    )
    if team:
        q = q.filter(Customer.region == team)
    return Decimal(str(q.scalar() or 0))


def daily_collections(session: Session, day: date, team: str | None = None) -> dict:
    collected, count = collected_for_day(session, day, team)
    outstanding = total_outstanding(session, team)
    recovery = (collected / outstanding * 100) if outstanding else Decimal("0")
    return {
        "date": day.isoformat(),
        "team": team,
        "collected_amount": float(round(collected, 2)),
        "payment_count": count,
        "ptp_count": ptp_count_for_day(session, day, team),
        "recovery_pct": float(round(recovery, 2)),
    }
'''

# (date, author, email, message, files to add or replace at this commit; None = full tree)
HISTORY = [
    ("2025-05-12T10:14:00+05:30", "Ravi Kumar", "ravi.kumar@collectpro.example",
     "feat: initial CollectPro service (payments, dashboard, dialer, messaging, reports)", "initial"),
    ("2025-07-08T16:40:00+05:30", "Sneha Iyer", "sneha.iyer@collectpro.example",
     "test(messaging): cover rejected and unknown WhatsApp templates", ["tests/test_messaging.py"]),
    ("2025-09-22T19:05:00+05:30", "Neha Joshi", "neha.joshi@collectpro.example",
     "refactor(dashboard): simplify daily aggregation query", ["collectpro/services/dashboard.py"]),
    ("2025-10-14T11:30:00+05:30", "Ravi Kumar", "ravi.kumar@collectpro.example",
     "chore(seed): generate historical JSONL logs for local dev", ["seed/generate_logs.py"]),
]
LATER_FILES = {"tests/test_messaging.py", "seed/generate_logs.py"}


def _wait_for_gitea(base: str, timeout_s: int = 180) -> None:
    deadline = time.time() + timeout_s
    while True:
        try:
            if httpx.get(f"{base}/api/healthz", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        if time.time() > deadline:
            raise RuntimeError("Gitea did not become healthy")
        time.sleep(2)


def _ensure_bot(client: httpx.Client, s) -> None:
    r = client.get(f"/api/v1/users/{s.gitea_bot_user}")
    if r.status_code == 200:
        return
    r = client.post("/api/v1/admin/users", json={
        "username": s.gitea_bot_user, "email": f"{s.gitea_bot_user}@resolve.local",
        "password": s.gitea_bot_password, "must_change_password": False, "full_name": "Resolve Bot",
        "login_name": s.gitea_bot_user, "source_id": 0,
    })
    if r.status_code not in (201, 422):
        raise RuntimeError(f"creating bot user failed: {r.status_code} {r.text}")
    log.info("gitea bot user created")


def _token_valid(base: str, token: str) -> bool:
    try:
        return httpx.get(f"{base}/api/v1/user", headers={"Authorization": f"token {token}"}, timeout=10).status_code == 200
    except httpx.HTTPError:
        return False


def _ensure_token(base: str, s) -> str:
    path = Path(s.gitea_token_file)
    if path.exists():
        token = path.read_text().strip()
        if token and _token_valid(base, token):
            return token
    name = f"resolve-{datetime.now(UTC):%Y%m%d%H%M%S}"
    r = httpx.post(f"{base}/api/v1/users/{s.gitea_bot_user}/tokens", auth=(s.gitea_bot_user, s.gitea_bot_password),
                   json={"name": name, "scopes": TOKEN_SCOPES}, timeout=15)
    if r.status_code != 201:
        raise RuntimeError(f"creating bot token failed: {r.status_code} {r.text}")
    token = r.json()["sha1"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token)
    os.chmod(path, 0o600)
    log.info("gitea token written", extra={"path": str(path)})
    return token


def _ensure_repo(base: str, token: str, owner: str, name: str) -> dict:
    h = {"Authorization": f"token {token}"}
    r = httpx.get(f"{base}/api/v1/repos/{owner}/{name}", headers=h, timeout=15)
    if r.status_code == 200:
        return r.json()
    r = httpx.post(f"{base}/api/v1/user/repos", headers=h, timeout=15, json={
        "name": name, "description": "CollectPro — debt-collection app (Resolve sandbox)",
        "private": False, "auto_init": False, "default_branch": "main",
    })
    if r.status_code not in (201, 409):
        raise RuntimeError(f"creating repo failed: {r.status_code} {r.text}")
    return httpx.get(f"{base}/api/v1/repos/{owner}/{name}", headers=h, timeout=15).json()


def _copy_tree(src: Path, dst: Path) -> None:
    def ignore(_dir, names):
        return [n for n in names if n in EXCLUDE_NAMES or Path(n).suffix in EXCLUDE_SUFFIXES]

    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)


def _git(cwd: Path, *args: str, env: dict | None = None) -> str:
    res = subprocess.run(["git", *args], cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} failed: {res.stderr.strip()}")
    return res.stdout


def _build_history(src: Path, work: Path) -> None:
    final = work.parent / "final"
    _copy_tree(src, final)
    work.mkdir(parents=True, exist_ok=True)
    _git(work, "init", "-q", "-b", "main")
    for when, author, email, message, files in HISTORY:
        if files == "initial":
            _copy_tree(final, work)
            for rel in LATER_FILES:
                (work / rel).unlink(missing_ok=True)
            (work / "collectpro/services/dashboard.py").write_text(DASHBOARD_BEFORE_REFACTOR, encoding="utf-8")
        else:
            for rel in files:
                (work / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(final / rel, work / rel)
        env = {"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": when,
               "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": email, "GIT_COMMITTER_DATE": when}
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", message, env=env)
    # Safety: ground truth must never reach the repo the agent can read.
    if any(p.name == "GROUND_TRUTH.md" for p in work.rglob("*")):
        raise RuntimeError("refusing to push GROUND_TRUTH.md")


def bootstrap_gitea() -> dict:
    s = get_settings()
    base = s.gitea_url.rstrip("/")
    owner, name = s.gitea_repo.split("/", 1)
    _wait_for_gitea(base)
    with httpx.Client(base_url=base, auth=(s.gitea_admin_user, s.gitea_admin_password), timeout=15) as admin:
        r = admin.get("/api/v1/user")
        if r.status_code != 200:
            raise RuntimeError(f"Gitea admin login failed ({r.status_code}); did gitea-init run?")
        _ensure_bot(admin, s)
    token = _ensure_token(base, s)
    repo = _ensure_repo(base, token, owner, name)
    pushed = False
    if repo.get("empty", True):
        src = Path(s.collectpro_source_dir)
        if not (src / "collectpro").is_dir():
            raise RuntimeError(f"CollectPro source not found at {src}")
        with tempfile.TemporaryDirectory(prefix="collectpro-") as tmp:
            work = Path(tmp) / "repo"
            _build_history(src, work)
            host = base.split("://", 1)
            remote = f"{host[0]}://{s.gitea_bot_user}:{token}@{host[1]}/{owner}/{name}.git"
            _git(work, "push", "-q", remote, "main:main")
        pushed = True
        log.info("collectpro pushed to gitea", extra={"repo": s.gitea_repo})
    try:  # tag the seeded tip so `demo reset` can restore main after a merged fix (TF-8); idempotent
        from resolve.seed.demo.reset import restore_main_to_baseline
        if pushed:
            restore_main_to_baseline()
    except Exception:  # noqa: BLE001 - the tag is a demo convenience; never fail bootstrap over it
        log.exception("could not create the demo-baseline tag")
    return {"repo": s.gitea_repo, "pushed": pushed, "token_file": s.gitea_token_file}


if __name__ == "__main__":
    from resolve.core.logging import configure_logging

    configure_logging()
    print(bootstrap_gitea())
