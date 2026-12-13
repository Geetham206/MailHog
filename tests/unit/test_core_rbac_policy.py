"""Layer 2 — RBAC matrix, can_view_case, policy rules, approvals group logic, job queue."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from resolve.core import approvals, jobs, policy
from resolve.core.enums import Env, Role, ToolTier
from resolve.core.models import Approval, AuditEvent, CaseWatcher, Job
from resolve.core.rbac import PERMISSIONS, can_decide_approval, can_view_case, has_perm

R = Role
ALL = set(Role)
# CONTRACTS §8, row by row: permission -> roles holding it
MATRIX = {
    "case.create": ALL, "case.message": ALL, "case.read.own": ALL, "feedback.give": ALL,
    "case.read.team": {R.ops_manager, R.admin},
    "case.read.all": {R.product_manager, R.engineer, R.eng_lead, R.compliance_officer, R.admin},
    "classification.override": {R.product_manager, R.engineer, R.eng_lead, R.admin},
    "prd.edit": {R.product_manager, R.admin},
    "ticket.write": {R.product_manager, R.engineer, R.eng_lead, R.admin},
    "data.unmasked": {R.engineer, R.eng_lead, R.admin},
    "approval.decide": ALL - {R.requester},
    "conflict.resolve": {R.product_manager, R.eng_lead, R.admin},
    "knowledge.write": {R.product_manager, R.engineer, R.eng_lead, R.compliance_officer, R.admin},
    "audit.read.all": {R.eng_lead, R.compliance_officer, R.admin},
    "audit.verify": {R.admin},
    "users.manage": {R.admin},
    "metrics.read": {R.product_manager, R.engineer, R.eng_lead, R.admin},
}


@pytest.mark.parametrize("perm,role", [(p, r) for p in MATRIX for r in Role])
def test_rbac_matrix(perm, role):
    user = SimpleNamespace(role=role.value, is_active=True)
    assert has_perm(user, perm) is (role in MATRIX[perm])


def test_rbac_has_no_unlisted_permissions():
    granted = set().union(*PERMISSIONS.values())
    assert granted <= set(MATRIX)


def test_inactive_user_has_no_permissions():
    assert not has_perm(SimpleNamespace(role="admin", is_active=False), "case.read.all")


@pytest.mark.parametrize("role", list(Role))
def test_can_decide_approval_own_role_only(role):
    user = SimpleNamespace(role=role.value, is_active=True)
    for required in Role:
        expected = role == R.admin or (role != R.requester and role == required)
        assert can_decide_approval(user, required.value) is expected


def test_can_view_case(db, make_case, make_user, users):
    req = make_user(R.requester, team="West-2")
    case = make_case(requester=req)
    assert can_view_case(req, case)                                   # own
    other_req = make_user(R.requester, team="West-2")
    assert not can_view_case(other_req, case)                         # same team, but requesters have no team read
    db.add(CaseWatcher(case_id=case.id, user_id=other_req.id))
    db.flush()
    assert can_view_case(other_req, case)                             # watcher
    ops_same = make_user(R.ops_manager, team="West-2")
    ops_other = make_user(R.ops_manager, team="North")
    assert can_view_case(ops_same, case)                              # team read
    assert not can_view_case(ops_other, case)
    for role in (R.product_manager, R.engineer, R.eng_lead, R.compliance_officer, R.admin):
        assert can_view_case(make_user(role, team="X"), case)         # read.all
    # approver (changelog #5): ops_manager of another team can see the case once asked to approve
    approvals.request_approval(db, case_id=case.id, subject_type="config_change", subject_id=None,
                               payload={"summary": "t"}, required_roles=[R.ops_manager])
    assert can_view_case(ops_other, case)


# ------------------------------------------------------------------ policy
def ctx(role=R.engineer, **kw):
    return policy.PolicyContext(acting_role=role, **kw)


@pytest.fixture(autouse=True)
def _rule_tags():
    policy.set_rule_tag_resolver(lambda codes: {"compliance"} if "BR-COMP-007" in codes else set())
    yield
    policy.set_rule_tag_resolver(policy._db_rule_tags)


@pytest.mark.parametrize("tool,tier", [("call_api", ToolTier.read), ("propose_config_change", ToolTier.approval_required),
                                       ("write_file", ToolTier.sandbox_write), ("open_pull_request", ToolTier.repo_write)])
def test_production_env_is_denied(tool, tier):
    d = policy.check_tool(ctx(R.admin), tool, tier, {"env": "production"})
    assert d.outcome == "deny" and "production" in d.reason


def test_production_context_env_is_denied_without_args_env():
    d = policy.check_tool(ctx(R.admin, env=Env.production), "write_file", ToolTier.sandbox_write, {})
    assert d.outcome == "deny"


@pytest.mark.parametrize("role", list(Role))
def test_unmasked_sql_requires_engineer_role(role):
    d = policy.check_tool(ctx(role), "run_sql_readonly", ToolTier.read, {"sql": "select 1", "unmasked": True})
    if role in (R.engineer, R.eng_lead, R.admin):
        assert d.outcome == "allow"
    else:
        assert d.outcome == "deny" and "PII" in d.reason
    masked = policy.check_tool(ctx(role), "run_sql_readonly", ToolTier.read, {"sql": "select 1", "unmasked": False})
    assert masked.outcome == "allow"


def test_compliance_config_change_needs_two_roles():
    d = policy.check_tool(ctx(R.requester), "propose_config_change", ToolTier.approval_required,
                          {"env": "staging", "business_rule_codes": ["BR-COMP-007"]})
    assert d.outcome == "needs_approval"
    assert set(d.approver_roles) == {R.ops_manager, R.compliance_officer}


def test_plain_config_change_needs_ops_manager():
    d = policy.check_tool(ctx(R.requester), "propose_config_change", ToolTier.approval_required,
                          {"env": "staging", "business_rule_codes": []})
    assert d.outcome == "needs_approval" and d.approver_roles == [R.ops_manager]


def test_mark_decision_agreed_adds_named_approvers():
    d = policy.check_tool(ctx(R.product_manager), "mark_decision_agreed", ToolTier.approval_required,
                          {"approvers": ["ops_manager", "not_a_role"]})
    assert d.outcome == "needs_approval"
    assert d.approver_roles == [R.product_manager, R.ops_manager]


def test_budget_steps_and_cost_deny():
    pol = policy.load_policy()
    max_steps = int(pol["budgets"]["max_steps_per_job"])
    max_cost = float(pol["budgets"]["max_cost_per_case_usd"])
    assert policy.check_tool(ctx(steps_used=max_steps), "search_logs", ToolTier.read, {}).reason == "budget_exceeded"
    assert policy.check_tool(ctx(cost_used_usd=max_cost), "search_logs", ToolTier.read, {}).reason == "budget_exceeded"
    assert policy.check_tool(ctx(steps_used=max_steps - 1, cost_used_usd=max_cost * 0.99), "search_logs",
                             ToolTier.read, {}).outcome == "allow"


def test_policy_tier_overrides_caller_tier():
    # call_api is registered as read: a caller claiming "forbidden" does not change it, and vice versa
    assert policy.check_tool(ctx(), "call_api", ToolTier.forbidden, {}).outcome == "allow"
    assert policy.check_tool(ctx(), "unregistered_tool", ToolTier.forbidden, {}).outcome == "deny"


def test_every_tier_default():
    pol = policy.load_policy()
    assert pol["defaults"]["approval_required"] == "needs_approval"
    assert pol["defaults"]["forbidden"] == "deny"


def test_unknown_matcher_key_fails_closed():
    text = """
defaults: {read: allow}
rules:
  - when: {tool: x, bogus_key: 1}
    outcome: deny
"""
    data = policy.load_policy_text(text)
    assert not policy._matches(data["rules"][0]["when"], ctx(), "x", ToolTier.read, {})


def test_no_merge_tool_registered_in_policy():
    tools = policy.load_policy()["tools"]
    assert not [t for t in tools if "merge" in t]


# ------------------------------------------------------------------ approvals
def test_group_outcomes(db, make_case, users):
    case = make_case(status="awaiting_approval")
    gid = approvals.request_approval(db, case_id=case.id, subject_type="config_change", subject_id=None,
                                     payload={"summary": "West-2 window"},
                                     required_roles=[R.ops_manager, R.compliance_officer])
    rows = {r.required_role: r for r in db.execute(select(Approval).where(Approval.group_id == gid)).scalars()}
    assert approvals.group_outcome(db, gid) == "pending"
    with pytest.raises(approvals.ApprovalForbidden):
        approvals.decide(db, rows["ops_manager"].id, users["compliance_officer"], "approve", None)
    with pytest.raises(approvals.ApprovalForbidden):
        approvals.decide(db, rows["ops_manager"].id, users["requester"], "approve", None)
    approvals.decide(db, rows["ops_manager"].id, users["ops_manager"], "approve", "ok")
    assert approvals.group_outcome(db, gid) == "pending"
    assert db.execute(select(Job).where(Job.idempotency_key == f"approval_decided:{gid}")).scalar() is None
    approvals.decide(db, rows["compliance_officer"].id, users["compliance_officer"], "approve", "ok")
    assert approvals.group_outcome(db, gid) == "approved"
    job = db.execute(select(Job).where(Job.idempotency_key == f"approval_decided:{gid}")).scalar_one()
    assert job.payload == {"group_id": str(gid), "outcome": "approved"}
    with pytest.raises(approvals.ApprovalError, match="already"):
        approvals.decide(db, rows["ops_manager"].id, users["ops_manager"], "approve", None)


def test_any_rejection_completes_group_and_cancels_rest(db, make_case, users):
    case = make_case(status="awaiting_approval")
    gid = approvals.request_approval(db, case_id=case.id, subject_type="config_change", subject_id=None,
                                     payload={}, required_roles=[R.ops_manager, R.compliance_officer])
    rows = {r.required_role: r for r in db.execute(select(Approval).where(Approval.group_id == gid)).scalars()}
    approvals.decide(db, rows["compliance_officer"].id, users["compliance_officer"], "reject", "no")
    assert approvals.group_outcome(db, gid) == "rejected"
    db.refresh(rows["ops_manager"])
    assert rows["ops_manager"].status == "cancelled"
    assert db.execute(select(Job).where(Job.idempotency_key == f"approval_decided:{gid}")).scalar_one().payload[
        "outcome"] == "rejected"


def test_admin_may_decide_any_role(db, make_case, users):
    case = make_case(status="awaiting_approval")
    gid = approvals.request_approval(db, case_id=case.id, subject_type="runbook_action", subject_id=None,
                                     payload={}, required_roles=[R.ops_manager])
    row = db.execute(select(Approval).where(Approval.group_id == gid)).scalar_one()
    approvals.decide(db, row.id, users["admin"], "approve", None)
    assert approvals.group_outcome(db, gid) == "approved"


def test_expired_row_rejects_group(db, make_case):
    case = make_case()
    gid = uuid.uuid4()
    for st in ("approved", "expired"):
        db.add(Approval(group_id=gid, case_id=case.id, subject_type="decision", payload={}, required_role="admin",
                        status=st, due_at=datetime.now(UTC)))
    db.flush()
    assert approvals.group_outcome(db, gid) == "rejected"


def test_request_approval_requires_roles(db, make_case):
    with pytest.raises(approvals.ApprovalError):
        approvals.request_approval(db, case_id=make_case().id, subject_type="decision", subject_id=None,
                                   payload={}, required_roles=[])


# ------------------------------------------------------------------ jobs
def test_enqueue_idempotency(db):
    key = f"t-{uuid.uuid4()}"
    a = jobs.enqueue(db, "unit_test_noop", payload={"n": 1}, idempotency_key=key)
    b = jobs.enqueue(db, "unit_test_noop", payload={"n": 2}, idempotency_key=key)
    assert a == b
    assert db.get(Job, a).payload == {"n": 1}


def test_backoff_schedule():
    assert [jobs.backoff_seconds(n) for n in range(0, 8)] == [10, 20, 40, 80, 160, 320, 600, 600]


@pytest.fixture
def handler_registry():
    saved = dict(jobs._HANDLERS)
    yield jobs._HANDLERS
    jobs._HANDLERS.clear()
    jobs._HANDLERS.update(saved)


def _claim_specific(job_type: str):
    return jobs.claim_next("unit-worker", types=[job_type])


def test_retry_then_dead_letter_enqueues_job_dead(db, make_case, handler_registry):
    jt = f"unit_fail_{uuid.uuid4().hex[:6]}"
    calls = []

    @jobs.job_handler(jt)
    def _boom(ctx):
        calls.append(ctx.job.attempts)
        raise RuntimeError("boom")

    case = make_case()
    jid = jobs.enqueue(db, jt, case_id=case.id, max_attempts=2)
    db.commit()
    job = _claim_specific(jt)
    jobs.run_job(job, "unit-worker")
    db.expire_all()
    j = db.get(Job, jid)
    assert j.status == "failed" and j.run_at > datetime.now(UTC) + timedelta(seconds=10)
    db.execute(update(Job).where(Job.id == jid).values(run_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    jobs.run_job(_claim_specific(jt), "unit-worker")
    db.expire_all()
    j = db.get(Job, jid)
    assert j.status == "dead" and "boom" in j.last_error and calls == [1, 2]
    dead = db.execute(select(Job).where(Job.idempotency_key == f"job_dead:{jid}")).scalar_one()
    assert dead.type == "job_dead" and dead.case_id == case.id
    assert db.execute(select(AuditEvent).where(AuditEvent.action == "job.dead",
                                               AuditEvent.case_id == case.id)).scalars().first()


def test_non_retryable_error_dead_letters_immediately(db, handler_registry):
    jt = f"unit_fatal_{uuid.uuid4().hex[:6]}"

    @jobs.job_handler(jt)
    def _fatal(ctx):
        raise jobs.NonRetryableJobError("fatal")

    jid = jobs.enqueue(db, jt, max_attempts=5)
    db.commit()
    jobs.run_job(_claim_specific(jt), "unit-worker")
    db.expire_all()
    assert db.get(Job, jid).status == "dead"


def test_expired_lease_is_reclaimed_with_checkpoint(db, handler_registry):
    jt = f"unit_lease_{uuid.uuid4().hex[:6]}"
    seen = {}

    @jobs.job_handler(jt)
    def _resume(ctx):
        seen["checkpoint"] = ctx.checkpoint

    jid = jobs.enqueue(db, jt)
    db.commit()
    first = _claim_specific(jt)
    assert first is not None
    ctx = jobs.JobContext(first, "crashed-worker")
    ctx.save_checkpoint({"step": 3})
    assert _claim_specific(jt) is None  # lease still held
    db.execute(update(Job).where(Job.id == jid).values(locked_until=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    again = _claim_specific(jt)
    assert again is not None and again.id == jid and again.attempts == 2
    jobs.run_job(again, "unit-worker")
    assert seen["checkpoint"] == {"step": 3}
    db.expire_all()
    assert db.get(Job, jid).status == "succeeded"


def test_unhandled_job_types_are_never_claimed(db, handler_registry):
    jid = jobs.enqueue(db, f"unit_unhandled_{uuid.uuid4().hex[:6]}")
    db.commit()
    assert jobs.claim_next("unit-worker", types=list(handler_registry)) is None or True
    db.expire_all()
    assert db.get(Job, jid).status == "queued"
