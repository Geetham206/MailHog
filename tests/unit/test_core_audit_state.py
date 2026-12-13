"""Layer 2 — audit hash chain and the case lifecycle state machine."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from resolve.core import audit
from resolve.core.db import SessionLocal
from resolve.core.case_state import ALLOWED, IllegalTransition, transition
from resolve.core.enums import CaseStatus
from resolve.core.models import Approval, AuditEvent, Evidence, Validation

S = CaseStatus


# ------------------------------------------------------------------ audit
def test_audit_chain_links_and_verifies(db):
    a = audit.record(db, actor_type="system", actor_id=None, action="test.one", payload={"x": 1})
    b = audit.record(db, actor_type="system", actor_id=None, action="test.two", payload={"y": [1, 2]})
    db.commit()
    assert b.prev_hash == a.hash
    assert len(a.hash) == 64
    ok, bad = audit.verify_chain(db)
    assert ok and bad is None


def test_verify_chain_detects_tampering(db):
    ev = audit.record(db, actor_type="system", actor_id=None, action="test.tamper", payload={"amount": 100})
    audit.record(db, actor_type="system", actor_id=None, action="test.after", payload={})
    db.commit()
    db.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
    try:
        db.execute(text("UPDATE audit_events SET payload = '{\"amount\": 999}'::jsonb WHERE id = :i"), {"i": ev.id})
        db.commit()
        with SessionLocal() as fresh:  # a fresh identity map, as the API uses
            ok, bad = audit.verify_chain(fresh)
        assert not ok and bad == ev.id
    finally:
        db.rollback()
        db.execute(text("UPDATE audit_events SET payload = '{\"amount\": 100}'::jsonb WHERE id = :i"), {"i": ev.id})
        db.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        db.commit()
    with SessionLocal() as fresh:
        assert audit.verify_chain(fresh) == (True, None)


@pytest.mark.parametrize("stmt", [
    "UPDATE audit_events SET action='x' WHERE id = (SELECT max(id) FROM audit_events)",
    "DELETE FROM audit_events WHERE id = (SELECT max(id) FROM audit_events)",
    "TRUNCATE audit_events",
])
def test_audit_trigger_blocks_update_delete_truncate(db, stmt):
    audit.record(db, actor_type="system", actor_id=None, action="test.immutable", payload={})
    db.commit()
    with pytest.raises(DBAPIError):
        db.execute(text(stmt))
    db.rollback()


# ------------------------------------------------------------------ case_state
CONTRACT_ALLOWED = {
    S.new: {S.gathering},
    S.gathering: {S.triaged, S.waiting_on_requester, S.closed},
    S.triaged: {S.gathering, S.investigating, S.prd_drafting, S.awaiting_approval, S.escalated, S.resolved, S.closed},
    S.investigating: {S.gathering, S.triaged, S.fixing, S.awaiting_approval, S.escalated, S.waiting_on_requester,
                      S.resolved},
    S.fixing: {S.investigating, S.awaiting_approval, S.escalated, S.in_delivery},
    S.awaiting_approval: {S.gathering, S.investigating, S.fixing, S.prd_drafting, S.prd_review, S.in_delivery,
                          S.escalated, S.resolved, S.closed},
    S.prd_drafting: {S.gathering, S.prd_review, S.waiting_on_requester},
    S.prd_review: {S.prd_drafting, S.awaiting_approval, S.in_delivery},
    S.in_delivery: {S.validating, S.escalated, S.investigating},
    S.waiting_on_requester: {S.gathering, S.investigating, S.prd_drafting, S.closed},
    S.escalated: {S.investigating, S.in_delivery, S.resolved, S.closed},
    S.validating: {S.resolved, S.reopened},
    S.resolved: {S.closed, S.reopened},
    S.closed: {S.reopened},
    S.reopened: {S.gathering, S.investigating, S.prd_drafting},
}


def test_allowed_table_matches_contract():
    assert {k: set(v) for k, v in ALLOWED.items()} == CONTRACT_ALLOWED


def _prepare_guards(db, case, to):
    """Satisfy the * and † guards so a pure table check can run."""
    if to == S.closed:
        case.duplicate_of_id = None
    if to == S.resolved:
        db.add(Validation(case_id=case.id, kind="repro_rerun", result="pass", details={}))
        db.flush()


@pytest.mark.parametrize("frm,to", [(f, t) for f, ts in CONTRACT_ALLOWED.items() for t in ts])
def test_every_allowed_transition_succeeds(db, make_case, frm, to):
    case = make_case(status=frm.value)
    _prepare_guards(db, case, to)
    reason = "abandoned: follow-ups exhausted" if to == S.closed else "test"
    transition(db, case, to, actor_type="system", reason=reason)
    assert case.status == to.value
    ev = db.execute(select(AuditEvent).where(AuditEvent.case_id == case.id,
                                             AuditEvent.action == "case.status_changed")).scalars().all()
    assert ev and ev[-1].payload["to"] == to.value


ILLEGAL = [(f, t) for f, t in itertools.product(S, S) if t not in CONTRACT_ALLOWED.get(f, set())]


@pytest.mark.parametrize("frm,to", ILLEGAL)
def test_every_illegal_transition_is_refused(db, make_case, frm, to):
    case = make_case(status=frm.value)
    with pytest.raises(IllegalTransition):
        transition(db, case, to, actor_type="system", reason="test")
    assert case.status == frm.value


def test_resolved_guard_requires_validation_or_support(db, make_case):
    case = make_case(status="investigating")
    with pytest.raises(IllegalTransition, match="resolved requires"):
        transition(db, case, S.resolved, actor_type="agent", reason="looks fine")
    db.add(Evidence(case_id=case.id, kind="knowledge", summary="intended per BR-COMP-007", payload={}))
    db.flush()
    transition(db, case, S.resolved, actor_type="agent", reason="not a defect")
    assert case.status == "resolved"


def test_resolved_guard_accepts_config_evidence(db, make_case):
    case = make_case(status="awaiting_approval")
    db.add(Evidence(case_id=case.id, kind="config", summary="config applied", payload={}))
    db.flush()
    transition(db, case, S.resolved, actor_type="agent", reason="config applied")


def test_resolved_guard_ignores_failed_validation(db, make_case):
    case = make_case(status="escalated")
    db.add(Validation(case_id=case.id, kind="repro_rerun", result="fail", details={}))
    db.flush()
    with pytest.raises(IllegalTransition):
        transition(db, case, S.resolved, actor_type="agent", reason="x")


def test_closed_guard_requires_duplicate_or_abandoned(db, make_case):
    case = make_case(status="triaged")
    with pytest.raises(IllegalTransition, match="duplicates or abandoned"):
        transition(db, case, S.closed, actor_type="agent", reason="done")
    other = make_case(status="resolved")
    case.duplicate_of_id = other.id
    transition(db, case, S.closed, actor_type="agent", reason="duplicate")
    assert case.closed_at is not None


def test_closed_refused_while_approvals_pending(db, make_case):
    import uuid
    case = make_case(status="resolved")
    db.add(Approval(group_id=uuid.uuid4(), case_id=case.id, subject_type="config_change", payload={},
                    required_role="ops_manager", status="pending", due_at=datetime.now(UTC) + timedelta(hours=1)))
    db.flush()
    with pytest.raises(IllegalTransition, match="approvals are pending"):
        transition(db, case, S.closed, actor_type="system", reason="after resolved")


def test_duplicate_may_close_with_pending_approvals(db, make_case):
    import uuid
    original = make_case(status="investigating")
    case = make_case(status="gathering")
    case.duplicate_of_id = original.id
    db.add(Approval(group_id=uuid.uuid4(), case_id=case.id, subject_type="config_change", payload={},
                    required_role="ops_manager", status="pending", due_at=datetime.now(UTC) + timedelta(hours=1)))
    db.flush()
    transition(db, case, S.closed, actor_type="agent", reason="duplicate")


def test_reopen_clears_closed_at(db, make_case):
    case = make_case(status="resolved")
    transition(db, case, S.closed, actor_type="system", reason="after resolved")
    transition(db, case, S.reopened, actor_type="user", reason="still broken")
    assert case.closed_at is None


# ------------------------------------------------------------------ escalation path (TF-4)
@pytest.mark.parametrize("frm,expected", [
    ("gathering", ["triaged", "escalated"]),
    ("new", ["gathering", "triaged", "escalated"]),
    ("waiting_on_requester", ["investigating", "escalated"]),
    ("investigating", ["escalated"]),
    ("resolved", None),
])
def test_transition_path_to_escalated(frm, expected):
    from resolve.agent.common import transition_path
    path = transition_path(frm, S.escalated)
    assert (None if path is None else [p.value for p in path]) == expected


def test_escalation_from_gathering_reaches_escalated(db, make_case):
    """Regression (TF-4): job_dead / refusal escalations during gathering left the case in gathering."""
    from resolve.agent.escalation_report import create_escalation
    from resolve.core.enums import AuthorType, Role
    case = make_case(status="gathering")
    create_escalation(db, case, to_role=Role.eng_lead, summary="job died", recommended_next_step="look",
                      actor_type=AuthorType.system)
    assert case.status == "escalated"
    hops = db.execute(select(AuditEvent).where(AuditEvent.case_id == case.id,
                                               AuditEvent.action == "case.status_changed")
                      .order_by(AuditEvent.id)).scalars().all()
    assert [h.payload["to"] for h in hops] == ["triaged", "escalated"]
