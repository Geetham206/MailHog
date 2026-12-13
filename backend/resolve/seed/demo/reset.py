"""`reset`: start a new demo epoch without deleting anything from the platform DB.

1. Every open case (status not `closed`, except the standing "Knowledge maintenance" system case) is closed
   with reason `demo_reset`: pending approvals → `cancelled`, scheduled follow-ups → `cancelled`, queued /
   retrying jobs → `dead` with `last_error = "cancelled: demo_reset"` (the metrics endpoint ignores these).
   Closing bypasses the lifecycle guards on purpose (an operator action, not an agent action) and is
   audited as `case.status_changed` with `reason: demo_reset` plus one `demo.reset` event per case.
2. CollectPro staging config is put back to the seeded values (West-2 window_end 18:00, North 19:00,
   messaging.default_template = payment_reminder_v3) through CollectPro's admin API. This is the seed
   state, not an agent change, so it does not go through the approval flow; it is audited as
   `demo.config_reset`.
3. In Gitea, open PRs from `resolve/case-*` branches are closed and those branches are deleted, and `main` is
   put back on the `demo-baseline` tag if a merged fix (the Closure scenario) moved it — otherwise BUG-DASH-1
   is already fixed on main and S-1/S-5 cannot be shown again (TF-8).
4. Knowledge learned from demo cases (resolution records `resolution:CASE-n` and approved-PRD items
   `prd:CASE-n:…` of cases created by `demo load` or closed by a reset) is removed. Cases closed by a reset are
   also ignored by duplicate search, recurrence clustering and the learning sweep, so a new epoch does not
   "remember" the previous run of the same scenario (TF-10). Users, the seeded
   knowledge base and the append-only audit log are untouched. Old cases stay visible (status closed).
"""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from sqlalchemy import func, select, update

from resolve.core import audit, events
from resolve.core.db import session_scope
from resolve.core.enums import ApprovalStatus, AuthorType, CaseStatus, FollowUpStatus, JobStatus
from resolve.core.logging import get_logger
from resolve.core.models import Approval, AuditEvent, Case, FollowUp, Job
from resolve.core.settings import get_settings

log = get_logger("resolve.demo")

MAINTENANCE_TITLE = "Knowledge maintenance (stale or conflicting items)"
CANCELLED_ERROR = "cancelled: demo_reset"
BRANCH_PREFIX = "resolve/case-"

# Seeded CollectPro staging values (sandbox/collectpro/seed/seed_db.py).
SEEDED_CONFIG = [
    ("calling_policy.window_end", "team:West-2", "18:00"),
    ("calling_policy.window_start", "team:West-2", "08:00"),
    ("calling_policy.window_end", "team:North", "19:00"),
    ("calling_policy.window_start", "team:North", "08:00"),
    ("messaging.default_template", "global", "payment_reminder_v3"),
]


def _close_open_cases(epoch: int) -> dict:
    now = datetime.now(UTC)
    closed: list[str] = []
    with session_scope() as db:
        cases = db.execute(
            select(Case).where(Case.status != CaseStatus.closed.value, Case.title != MAINTENANCE_TITLE)
            .order_by(Case.number).with_for_update()
        ).scalars().all()
        ids = [c.id for c in cases]
        n_appr = n_fu = n_jobs = 0
        if ids:
            n_appr = db.execute(
                update(Approval).where(Approval.case_id.in_(ids), Approval.status == ApprovalStatus.pending.value)
                .values(status=ApprovalStatus.cancelled.value, decided_at=now, comment="demo_reset")
            ).rowcount
            n_fu = db.execute(
                update(FollowUp).where(FollowUp.case_id.in_(ids), FollowUp.status == FollowUpStatus.scheduled.value)
                .values(status=FollowUpStatus.cancelled.value)
            ).rowcount
            n_jobs = db.execute(
                update(Job).where(Job.case_id.in_(ids),
                                  Job.status.in_([JobStatus.queued.value, JobStatus.failed.value]))
                .values(status=JobStatus.dead.value, last_error=CANCELLED_ERROR, locked_by=None, locked_until=None)
            ).rowcount
        for c in cases:
            frm = c.status
            c.status = CaseStatus.closed.value
            c.closed_at = now
            payload = {"from": frm, "to": CaseStatus.closed.value, "reason": "demo_reset"}
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="case.status_changed",
                         case_id=c.id, payload=payload)
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="demo.reset",
                         case_id=c.id, payload={"epoch": epoch, "previous_status": frm})
            events.publish(db, c.id, "status.changed", payload)
            closed.append(c.display_id)
    return {"closed_cases": closed, "approvals_cancelled": n_appr, "follow_ups_cancelled": n_fu,
            "jobs_cancelled": n_jobs}


def _retire_demo_knowledge() -> list[str]:
    """Delete knowledge items learned from scenario cases (see module doc, step 4). Returns their sources."""
    from resolve.core.models import KnowledgeItem
    with session_scope() as db:
        # scenario cases, and every case a reset closed (incl. "Recurring: …" problem cases built from them)
        demo_numbers = {n for (n,) in db.execute(
            select(Case.number).join(AuditEvent, AuditEvent.case_id == Case.id)
            .where(AuditEvent.action.in_(["demo.scenario_loaded", "demo.reset"]))).all()}
        items = db.execute(select(KnowledgeItem).where(
            KnowledgeItem.source.like("resolution:CASE-%") | KnowledgeItem.source.like("prd:CASE-%"))).scalars().all()
        removed = []
        for k in items:
            try:
                num = int(k.source.split("CASE-", 1)[1].split(":", 1)[0])
            except ValueError:
                continue
            if num in demo_numbers:
                removed.append(k.source)
                db.delete(k)
        if removed:
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="demo.knowledge_removed",
                         payload={"sources": removed})
        return removed


def _reset_config() -> list[dict]:
    s = get_settings()
    out = []
    with httpx.Client(base_url=s.collectpro_base_url, timeout=15.0) as client:
        for key, scope, value in SEEDED_CONFIG:
            try:
                r = client.put(f"/admin/config/{key}", json={"scope": scope, "value": value, "env": "staging"},
                               headers={"X-Admin-Token": s.collectpro_admin_token})
                ok = r.status_code < 400
                out.append({"key": key, "scope": scope, "value": value, "ok": ok,
                            "old_value": r.json().get("old_value") if ok else None,
                            "error": None if ok else f"{r.status_code} {r.text[:200]}"})
            except httpx.HTTPError as exc:
                out.append({"key": key, "scope": scope, "value": value, "ok": False, "error": str(exc)})
    return out


def _reset_gitea() -> dict:
    from resolve.integrations.gitutil import read_token

    s = get_settings()
    owner, repo = s.gitea_repo.split("/", 1)
    base = s.gitea_url.rstrip("/") + f"/api/v1/repos/{owner}/{repo}"
    closed_prs: list[int] = []
    deleted: list[str] = []
    errors: list[str] = []
    with httpx.Client(base_url=base, timeout=20.0,
                      headers={"Authorization": f"token {read_token()}", "Accept": "application/json"}) as client:
        for page in range(1, 50):
            r = client.get("/pulls", params={"state": "open", "page": page, "limit": 50})
            r.raise_for_status()
            items = r.json() or []
            for pr in items:
                head = (pr.get("head") or {}).get("ref") or ""
                if head.startswith(BRANCH_PREFIX):
                    rr = client.patch(f"/pulls/{pr['number']}", json={"state": "closed"})
                    (closed_prs.append(pr["number"]) if rr.status_code < 400
                     else errors.append(f"PR #{pr['number']}: {rr.status_code}"))
            if len(items) < 50:
                break
        names: list[str] = []
        for page in range(1, 50):
            r = client.get("/branches", params={"page": page, "limit": 50})
            r.raise_for_status()
            items = r.json() or []
            names += [b["name"] for b in items if str(b.get("name", "")).startswith(BRANCH_PREFIX)]
            if len(items) < 50:
                break
        for name in names:
            rr = client.delete(f"/branches/{quote(name, safe='/')}")
            (deleted.append(name) if rr.status_code < 400 else errors.append(f"branch {name}: {rr.status_code}"))
    try:
        main = restore_main_to_baseline()
    except Exception as exc:  # noqa: BLE001
        log.exception("restoring gitea main failed")
        main = {"error": str(exc)}
    return {"prs_closed": closed_prs, "branches_deleted": deleted, "main": main, "errors": errors}


# ---------------------------------------------------------------- main ← demo-baseline (TF-8)
BASELINE_TAG = "demo-baseline"


def _api(client: httpx.Client, path: str) -> dict | list | None:
    r = client.get(path)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def _infer_baseline(client: httpx.Client, main_sha: str) -> str:
    """For repos seeded before the tag existed: follow main's first parents back past merge commits of
    resolve/* pull requests; the first non-merge commit is the seeded tip."""
    sha = main_sha
    for _ in range(200):
        c = _api(client, f"/git/commits/{sha}")
        parents = (c or {}).get("parents") or []
        msg = ((c or {}).get("commit") or {}).get("message", "")
        if len(parents) > 1 and "resolve/" in msg:
            sha = parents[0]["sha"]
            continue
        return sha
    raise RuntimeError("could not find the demo baseline in main's history")


def restore_main_to_baseline() -> dict:
    """Ensure the demo-baseline tag exists (create it from the seeded tip if missing), then force main back
    to it if anything was merged since. Returns {"baseline", "main_before", "restored"}."""
    import tempfile
    from pathlib import Path

    from resolve.integrations.gitutil import git, read_token, repo_url

    s = get_settings()
    owner, repo = s.gitea_repo.split("/", 1)
    base = s.gitea_url.rstrip("/") + f"/api/v1/repos/{owner}/{repo}"
    with httpx.Client(base_url=base, timeout=20.0,
                      headers={"Authorization": f"token {read_token()}", "Accept": "application/json"}) as client:
        main_sha = _api(client, "/branches/main")["commit"]["id"]
        tag = _api(client, f"/tags/{BASELINE_TAG}")
        if tag:
            baseline = tag["commit"]["sha"]
        else:
            baseline = _infer_baseline(client, main_sha)
            r = client.post("/tags", json={"tag_name": BASELINE_TAG, "target": baseline,
                                           "message": "Seeded CollectPro state for demos (demo reset restores main)"})
            r.raise_for_status()
    if main_sha == baseline:
        return {"baseline": baseline, "main_before": main_sha, "restored": False}
    with tempfile.TemporaryDirectory(prefix="demo-reset-") as tmp:
        work = Path(tmp)
        git(work, "init", "-q")
        git(work, "fetch", "-q", repo_url(), f"refs/tags/{BASELINE_TAG}", auth=True)
        git(work, "push", "-q", "--force", repo_url(), f"{baseline}:refs/heads/main", auth=True)
    log.info("gitea main restored to the demo baseline", extra={"from": main_sha, "to": baseline})
    return {"baseline": baseline, "main_before": main_sha, "restored": True}


def reset(*, skip_gitea: bool = False, skip_config: bool = False) -> dict:
    with session_scope() as db:
        epoch = (db.execute(select(func.count()).select_from(AuditEvent)
                            .where(AuditEvent.action == "demo.epoch_started")).scalar() or 0) + 1
    result: dict = {"epoch": epoch, **_close_open_cases(epoch), "knowledge_removed": _retire_demo_knowledge()}
    if not skip_config:
        result["config"] = _reset_config()
    if not skip_gitea:
        try:
            result["gitea"] = _reset_gitea()
        except Exception as exc:  # noqa: BLE001 - report and continue: the DB epoch is already started
            log.exception("gitea reset failed")
            result["gitea"] = {"error": str(exc)}
    with session_scope() as db:
        if result.get("config"):
            audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="demo.config_reset",
                         payload={"epoch": epoch, "config": result["config"]})
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="demo.epoch_started",
                     payload={k: v for k, v in result.items() if k != "config"})
    log.info("demo epoch started", extra={"epoch": epoch, "closed": len(result["closed_cases"])})
    return result
