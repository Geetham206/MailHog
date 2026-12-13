"""Validation against the original problem (E-7) and reopening on failure (E-8).

Kinds (ValidationKind):
- `repro_rerun`: a fresh worktree on merged `main` (WorkspaceAdapter.create) + the TestRunner (unit +
  acceptance). Infrastructure errors raise (the job retries; dead jobs are escalated), they never reopen.
- `metric_check`: runs the PRD success-metric SQL (`success_metrics[].method` = `sql: SELECT …`) and compares
  the first numeric value with the target. Before the timeframe has elapsed it records a pending row and
  schedules a re-check.
- `requester_confirmation`: asks the requester ("Is the number correct now?") with a message, a notification
  and a follow-up; answered through `POST /cases/{id}/confirm-resolution` or the agent tool.

A validation **round** is everything since the case last entered `validating`. Any fail → reopen
(`validating → reopened`, audit `case.reopened` with the evidence, `agent_turn{trigger:"validation",
result:"fail"}`). All recorded kinds pass and nothing pending → `resolved`, the requester is notified and
`case_auto_close` is scheduled 3 days later unless they object.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.agent.common import transition_if_allowed
from resolve.core import audit, case_state, events, jobs
from resolve.core.enums import (
    AuthorType,
    CaseStatus,
    CaseType,
    FollowUpKind,
    ValidationKind,
    ValidationResult,
)
from resolve.core.logging import get_logger
from resolve.core.models import AuditEvent, Case, FixAttempt, FollowUp, Prd, Ticket, Validation
from resolve.ownership import followups
from resolve.ownership.progress import post_progress

log = get_logger(__name__)

AUTO_CLOSE_AFTER = timedelta(days=3)
VR = ValidationResult
REPRO_ATTEMPT_BASE = 100  # validation worktrees use attempt numbers 101, 102, … (never pushed)


class ValidationInfraError(RuntimeError):
    """The check could not run (container, git, DB): retry; never reopen on this."""


# ---------------------------------------------------------------- round bookkeeping
def validating_since(db: Session, case: Case) -> datetime | None:
    rows = db.execute(select(AuditEvent.ts, AuditEvent.payload).where(
        AuditEvent.case_id == case.id, AuditEvent.action == "case.status_changed").order_by(AuditEvent.id.desc())
        .limit(50)).all()
    for ts, payload in rows:
        if (payload or {}).get("to") == CaseStatus.validating.value:
            return ts
    return None


def round_validations(db: Session, case: Case) -> list[Validation]:
    since = validating_since(db, case)
    q = select(Validation).where(Validation.case_id == case.id)
    if since is not None:
        q = q.where(Validation.created_at >= since)
    return list(db.execute(q.order_by(Validation.created_at)).scalars())


def ensure_validating(db: Session, case: Case, reason: str) -> bool:
    if case.status == CaseStatus.validating.value:
        return True
    if case.status in (CaseStatus.awaiting_approval.value, CaseStatus.escalated.value, CaseStatus.fixing.value):
        transition_if_allowed(db, case, CaseStatus.in_delivery, actor_type=AuthorType.system.value, reason=reason)
    return transition_if_allowed(db, case, CaseStatus.validating, actor_type=AuthorType.system.value, reason=reason)


def record(db: Session, case: Case, kind: ValidationKind | str, result: ValidationResult | str, details: dict,
           *, actor_type: str = AuthorType.system.value, actor_id: UUID | None = None) -> Validation:
    v = Validation(case_id=case.id, kind=ValidationKind(kind).value, result=ValidationResult(result).value,
                   details=details)
    db.add(v)
    db.flush()
    audit.record(db, actor_type=actor_type, actor_id=actor_id, action="validation.recorded", case_id=case.id,
                 payload={"validation_id": str(v.id), "kind": v.kind, "result": v.result,
                          "summary": str(details.get("summary") or "")[:500]})
    events.publish(db, case.id, "investigation.updated", {"validation_id": str(v.id), "kind": v.kind,
                                                          "result": v.result})
    return v


# ---------------------------------------------------------------- kinds
def run_repro(db: Session, case: Case, *, adapters) -> Validation:
    n = REPRO_ATTEMPT_BASE + 1 + len([v for v in db.execute(select(Validation.id).where(
        Validation.case_id == case.id, Validation.kind == ValidationKind.repro_rerun.value)).scalars()])
    attempt = db.execute(select(FixAttempt).where(FixAttempt.case_id == case.id, FixAttempt.pr_url.is_not(None))
                         .order_by(FixAttempt.attempt_no.desc()).limit(1)).scalar_one_or_none()
    try:
        ws = adapters.workspace.create(case.id, n)
        report = adapters.test_runner.run(str(ws.path), include_acceptance=True)
    except Exception as exc:  # noqa: BLE001
        raise ValidationInfraError(f"repro rerun could not run: {exc}") from exc
    if getattr(report, "infrastructure_error", None):
        raise ValidationInfraError(f"test runner infrastructure error: {report.infrastructure_error}")
    ok = report.ok() if callable(getattr(report, "ok", None)) else bool(report.ok)
    data = report.model_dump(mode="json") if hasattr(report, "model_dump") else dict(report)
    summary = (f"Re-ran the unit + acceptance suites on merged main ({getattr(ws, 'base_sha', '')[:10]}): "
               f"{data.get('passed')} passed, {data.get('failed')} failed, {data.get('errors')} errors.")
    return record(db, case, ValidationKind.repro_rerun, VR.passed if ok else VR.fail,
                  {"summary": summary, "base_sha": getattr(ws, "base_sha", None), "branch": getattr(ws, "branch", None),
                   "pr_url": attempt.pr_url if attempt else None, "report": data})


_TARGET_RE = re.compile(r"(<=|>=|≤|≥|<|>|=)?\s*(-?\d+(?:\.\d+)?)")
_TIMEFRAME_RE = re.compile(r"(\d+)\s*(day|week|month)", re.I)


def parse_target(target: str, baseline) -> tuple[str, float] | None:
    m = _TARGET_RE.search(str(target or ""))
    if not m:
        return None
    op = {"≤": "<=", "≥": ">="}.get(m.group(1) or "", m.group(1) or "")
    value = float(m.group(2))
    if not op:
        try:
            op = "<=" if baseline is not None and float(re.sub(r"[^\d.\-]", "", str(baseline))) > value else ">="
        except ValueError:
            op = ">="
    return op, value


def timeframe_days(text: str) -> int | None:
    m = _TIMEFRAME_RE.search(str(text or ""))
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    return n * {"day": 1, "week": 7, "month": 30}[unit]


def _compare(op: str, actual: float, target: float) -> bool:
    return {"<=": actual <= target, ">=": actual >= target, "<": actual < target, ">": actual > target,
            "=": abs(actual - target) < 1e-9}[op]


def delivered_at(db: Session, case: Case) -> datetime:
    ts = db.execute(select(Ticket.updated_at).where(Ticket.case_id == case.id).order_by(Ticket.updated_at.desc())
                    .limit(1)).scalar()
    return ts or datetime.now(UTC)


def sql_metrics(db: Session, case: Case) -> tuple[Prd | None, list[dict]]:
    from resolve.pm import prd as prdmod

    p = prdmod.prd_for_case(db, case.id)
    if p is None:
        return None, []
    v = prdmod.get_version(db, p.id, p.approved_version or p.current_version)
    metrics = (v.content or {}).get("success_metrics") or [] if v else []
    return p, [m for m in metrics if str(m.get("method") or "").strip().lower().startswith("sql:")]


def run_metric_check(db: Session, case: Case, *, adapters) -> Validation:
    _, metrics = sql_metrics(db, case)
    start = delivered_at(db, case)
    results, waiting_until = [], None
    for m in metrics:
        days = timeframe_days(m.get("timeframe"))
        due = start + timedelta(days=days) if days else start
        if due > datetime.now(UTC):
            waiting_until = max(waiting_until or due, due)
            results.append({"metric": m.get("name"), "status": "waiting", "check_at": due.isoformat()})
            continue
        sql = str(m["method"]).split(":", 1)[1].strip()
        try:
            res = adapters.sql.query(sql, unmasked=False, limit=5)
        except Exception as exc:  # noqa: BLE001
            raise ValidationInfraError(f"metric SQL failed for {m.get('name')}: {exc}") from exc
        actual = None
        for row in res.get("rows") or []:
            for val in (row.values() if isinstance(row, dict) else row):
                try:
                    actual = float(val)
                    break
                except (TypeError, ValueError):
                    continue
            if actual is not None:
                break
        tgt = parse_target(m.get("target"), m.get("baseline"))
        if actual is None or tgt is None:
            results.append({"metric": m.get("name"), "status": "fail", "actual": actual, "target": m.get("target"),
                            "reason": "could not read a numeric value or parse the target"})
            continue
        passed = _compare(tgt[0], actual, tgt[1])
        results.append({"metric": m.get("name"), "status": "pass" if passed else "fail", "actual": actual,
                        "target": m.get("target"), "op": tgt[0], "baseline": m.get("baseline"), "sql": sql})
    if any(r["status"] == "fail" for r in results):
        result = VR.fail
    elif waiting_until is not None:
        result = VR.pending
        jobs.enqueue(db, "validation_run", case_id=case.id, run_at=waiting_until,
                     payload={"case_id": str(case.id), "kind": ValidationKind.metric_check.value, "recheck": True},
                     idempotency_key=f"validation:metric_check:{case.id}:{waiting_until.date().isoformat()}")
    else:
        result = VR.passed
    summary = "; ".join(f"{r['metric']}: {r['status']}" + (f" (actual {r.get('actual')} vs target {r.get('target')})"
                                                           if "actual" in r else f" (check at {r.get('check_at')})")
                        for r in results)
    return record(db, case, ValidationKind.metric_check, result, {"summary": summary, "metrics": results})


def request_confirmation(db: Session, case: Case, *, question: str | None = None) -> Validation:
    if question is None:
        question = ("Is the number correct now?" if case.type in (CaseType.bug.value, CaseType.config_ops.value)
                    else "Does what was delivered solve the problem you raised?")
    v = record(db, case, ValidationKind.requester_confirmation, VR.pending,
               {"summary": f"Asked the requester: {question}", "question": question})
    post_progress(db, case, f"{question} Please confirm on the case (yes / no, with a comment if not).", email=True,
                  milestone="validation.requester_confirmation")
    followups.schedule(db, case_id=case.id, target_user_id=case.requester_id, kind=FollowUpKind.validation_check,
                       reason=f"Confirm the outcome of CASE-{case.number} [validation:{v.id}]",
                       actor_type=AuthorType.system.value)
    return v


def record_confirmation(db: Session, case: Case, *, resolved: bool, comment: str | None, user_id: UUID | None,
                        actor_type: str = AuthorType.user.value) -> dict:
    pending = [v for v in round_validations(db, case) if v.kind == ValidationKind.requester_confirmation.value
               and v.result == VR.pending.value]
    details = {"summary": f"Requester {'confirmed' if resolved else 'did not confirm'} the outcome"
                          + (f": {comment}" if comment else ""), "comment": comment,
               "user_id": str(user_id) if user_id else None}
    for v in pending:  # close the open question rows of this round
        v.result = VR.passed.value if resolved else VR.fail.value
        v.details = {**(v.details or {}), "answer": details}
    db.flush()
    for f in db.execute(select(FollowUp).where(FollowUp.case_id == case.id, FollowUp.status == "scheduled",
                                               FollowUp.kind == FollowUpKind.validation_check.value)).scalars():
        f.status = "done"
    v = record(db, case, ValidationKind.requester_confirmation, VR.passed if resolved else VR.fail, details,
               actor_type=actor_type, actor_id=user_id)
    if not resolved:
        reopen(db, case, reason=f"requester reported the outcome is not correct: {comment or 'no comment'}",
               evidence={"validation_id": str(v.id), "comment": comment}, actor_type=actor_type, actor_id=user_id)
        return {"result": "fail", "status": case.status, "validation_id": str(v.id)}
    if case.status not in (CaseStatus.resolved.value, CaseStatus.validating.value, CaseStatus.closed.value):
        ensure_validating(db, case, "requester confirmed the outcome")
    if case.status in (CaseStatus.resolved.value,):
        case_state.transition(db, case, CaseStatus.closed, actor_type=actor_type, actor_id=user_id,
                              reason="requester confirmed the resolution")
        _after_close(db, case)
    elif case.status == CaseStatus.validating.value:
        evaluate(db, case)
        if case.status == CaseStatus.resolved.value:
            case_state.transition(db, case, CaseStatus.closed, actor_type=actor_type, actor_id=user_id,
                                  reason="requester confirmed the resolution")
            _after_close(db, case)
    return {"result": "pass", "status": case.status, "validation_id": str(v.id)}


# ---------------------------------------------------------------- outcome
def reopen(db: Session, case: Case, *, reason: str, evidence: dict, actor_type: str = AuthorType.system.value,
           actor_id: UUID | None = None) -> bool:
    if case.status == CaseStatus.reopened.value:
        return True
    if case.status == CaseStatus.in_delivery.value:
        transition_if_allowed(db, case, CaseStatus.validating, actor_type=actor_type, reason=reason)
    if not case_state.can_transition(case.status, CaseStatus.reopened):
        log.info("cannot reopen from status", extra={"status": case.status})
        return False
    case_state.transition(db, case, CaseStatus.reopened, actor_type=actor_type, actor_id=actor_id, reason=reason)
    ev = audit.record(db, actor_type=actor_type, actor_id=actor_id, action="case.reopened", case_id=case.id,
                      payload={"reason": reason, "evidence": evidence})
    jobs.enqueue(db, "agent_turn", case_id=case.id,
                 payload={"trigger": "validation", "result": "fail", "reason": reason, "evidence": evidence},
                 idempotency_key=f"reopen:{case.id}:{ev.id}")
    post_progress(db, case, "I've reopened this case: the check after delivery did not pass "
                            f"({reason[:300]}). I'm looking at it again, starting from what we already learned.",
                  email=True, milestone="case.reopened")
    return True


def evaluate(db: Session, case: Case) -> str:
    """Decide the round outcome: 'fail' (reopened), 'pass' (resolved) or 'pending'."""
    if case.status != CaseStatus.validating.value:
        return "n/a"
    latest: dict[str, Validation] = {}
    for v in round_validations(db, case):
        latest[v.kind] = v
    if not latest:
        return "pending"
    failed = [v for v in latest.values() if v.result == VR.fail.value]
    if failed:
        reopen(db, case, reason="validation failed: " + "; ".join(str((v.details or {}).get("summary"))[:200]
                                                                   for v in failed),
               evidence={"validation_ids": [str(v.id) for v in failed]})
        return "fail"
    if any(v.result == VR.pending.value for v in latest.values()):
        return "pending"
    case_state.transition(db, case, CaseStatus.resolved, actor_type=AuthorType.system.value,
                          reason="all validations passed: " + ", ".join(sorted(latest)))
    post_progress(db, case, "Good news — the checks passed and I've marked this case resolved. If the problem "
                            "is still there, tell me (or use “not resolved”) within 3 days and I'll reopen it; "
                            "otherwise it closes automatically.", email=True, milestone="case.resolved")
    jobs.enqueue(db, "case_auto_close", case_id=case.id, run_at=datetime.now(UTC) + AUTO_CLOSE_AFTER,
                 payload={"case_id": str(case.id)}, idempotency_key=f"auto_close:{case.id}:{datetime.now(UTC):%Y%m%d%H%M}")
    _after_resolve(db, case)
    return "pass"


def _after_resolve(db: Session, case: Case) -> None:
    try:
        from resolve.knowledge.resolution_records import on_case_resolved
    except ImportError:
        return
    try:
        on_case_resolved(db, case)
    except Exception:  # noqa: BLE001 - learning must never block the outcome
        log.exception("resolution record failed")


def _after_close(db: Session, case: Case) -> None:
    _after_resolve(db, case)


def auto_close(db: Session, case: Case) -> bool:
    if case.status != CaseStatus.resolved.value:
        return False
    case_state.transition(db, case, CaseStatus.closed, actor_type=AuthorType.system.value,
                          reason="closed automatically 3 days after resolution (no objection)")
    post_progress(db, case, "This case is now closed. Thanks! If it comes back, reply here and I'll reopen it.",
                  milestone="case.closed")
    _after_close(db, case)
    return True


def run(db: Session, case: Case, kind: str, *, adapters) -> dict:
    kind = ValidationKind(kind)
    if case.status in (CaseStatus.closed.value, CaseStatus.reopened.value):
        return {"skipped": f"case is {case.status}"}
    if case.status == CaseStatus.resolved.value and kind != ValidationKind.requester_confirmation:
        return {"skipped": "case already resolved"}
    ensure_validating(db, case, f"validation started: {kind.value}")
    if kind == ValidationKind.repro_rerun:
        v = run_repro(db, case, adapters=adapters)
    elif kind == ValidationKind.metric_check and sql_metrics(db, case)[1]:
        v = run_metric_check(db, case, adapters=adapters)
    else:  # requester_confirmation, or a metric check with nothing SQL-measurable in the PRD
        v = request_confirmation(db, case)
    outcome = evaluate(db, case)
    return {"validation_id": str(v.id), "kind": v.kind, "result": v.result, "round_outcome": outcome,
            "case_status": case.status}
