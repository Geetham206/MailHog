"""Layer 2 — ownership: sweeps are idempotent, PR merged → validation, failures reopen, quiet hours,
recurrence → problem case."""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update

from resolve.core import approvals
from resolve.core.enums import Role
from resolve.core.models import (
    Approval,
    AuditEvent,
    Case,
    FixAttempt,
    FollowUp,
    Job,
    Notification,
    Ticket,
)
from resolve.integrations import notifier as notifier_mod
from resolve.ownership import followups, sweeps, validation


def _count(db, model, *where):
    return db.execute(select(func.count()).select_from(model).where(*where)).scalar()


def _audits(db, case_id, action):
    return _count(db, AuditEvent, AuditEvent.case_id == case_id, AuditEvent.action == action)


# ------------------------------------------------------------------ approvals sweep
def test_approval_sweep_reminder_is_idempotent(db, make_case, users):
    case = make_case(status="awaiting_approval")
    gid = approvals.request_approval(db, case_id=case.id, subject_type="config_change", subject_id=None,
                                     payload={"summary": "x"}, required_roles=[Role.ops_manager], due_in_hours=1)
    # overdue by a little: created 1h10m ago, due 10m ago → reminder window (< 2x span)
    db.execute(update(Approval).where(Approval.group_id == gid).values(
        created_at=datetime.now(UTC) - timedelta(minutes=70), due_at=datetime.now(UTC) - timedelta(minutes=10)))
    db.flush()
    sweeps.approval_sweep(db)
    sweeps.approval_sweep(db)
    assert _audits(db, case.id, "approval.reminded") == 1


def test_approval_sweep_escalates_then_expires(db, make_case, users):
    case = make_case(status="awaiting_approval")
    gid = approvals.request_approval(db, case_id=case.id, subject_type="config_change", subject_id=None,
                                     payload={}, required_roles=[Role.ops_manager, Role.compliance_officer],
                                     due_in_hours=1)
    now = datetime.now(UTC)
    db.execute(update(Approval).where(Approval.group_id == gid).values(
        created_at=now - timedelta(hours=2, minutes=30), due_at=now - timedelta(hours=1, minutes=30)))
    db.flush()
    sweeps.approval_sweep(db)
    sweeps.approval_sweep(db)
    assert _audits(db, case.id, "approval.escalated") == 2  # one per row, not repeated
    db.execute(update(Approval).where(Approval.group_id == gid).values(created_at=now - timedelta(hours=4), due_at=now - timedelta(hours=3)))
    db.flush()
    sweeps.approval_sweep(db)
    assert approvals.group_outcome(db, gid) == "rejected"
    job = db.execute(select(Job).where(Job.idempotency_key == f"approval_decided:{gid}")).scalar_one()
    assert job.payload["expired"] is True
    sweeps.approval_sweep(db)
    assert _count(db, Job, Job.idempotency_key == f"approval_decided:{gid}") == 1


# ------------------------------------------------------------------ follow-ups
def test_followup_sweep_cadence_and_idempotency(db, make_case, users):
    case = make_case(status="waiting_on_requester")
    f = followups.schedule(db, case_id=case.id, target_user_id=users["requester"].id, kind="info_request",
                           reason=f"need the date {uuid.uuid4()}", at=datetime.now(UTC) - timedelta(minutes=1))
    again = followups.schedule(db, case_id=case.id, target_user_id=users["requester"].id, kind="info_request",
                               reason=f.reason, at=datetime.now(UTC))
    assert again.id == f.id
    sweeps.followup_sweep(db)
    sweeps.followup_sweep(db)
    db.refresh(f)
    assert f.attempts == 1 and f.next_run_at > datetime.now(UTC) + timedelta(hours=23)
    # attempt 3 escalates to the manager role (ops_manager for a requester)
    for _ in range(2):
        db.execute(update(FollowUp).where(FollowUp.id == f.id).values(next_run_at=datetime.now(UTC)))
        sweeps.followup_sweep(db)
    db.refresh(f)
    assert f.attempts == 3
    sent = db.execute(select(AuditEvent).where(AuditEvent.case_id == case.id, AuditEvent.action == "followup.sent")
                      .order_by(AuditEvent.id)).scalars().all()
    assert sent[-1].payload["level"] == 3 and str(users["ops_manager"].id) in sent[-1].payload["recipients"]
    # exhausted → handed back to the agent once
    db.execute(update(FollowUp).where(FollowUp.id == f.id).values(next_run_at=datetime.now(UTC)))
    sweeps.followup_sweep(db)
    sweeps.followup_sweep(db)
    db.refresh(f)
    assert f.status == "done"
    assert _count(db, Job, Job.idempotency_key == f"followup_exhausted:{f.id}") == 1


# ------------------------------------------------------------------ tickets / delivery
def test_ticket_sweep_stale_followup_idempotent(db, make_case, users):
    case = make_case(status="in_delivery")
    t = Ticket(case_id=case.id, key=f"RES-U{uuid.uuid4().hex[:6]}", kind="task", title="stale", description="",
               acceptance_criteria=[], status="in_progress", assignee_id=users["engineer"].id)
    db.add(t)
    db.flush()
    db.execute(update(Ticket).where(Ticket.id == t.id).values(updated_at=datetime.now(UTC) - timedelta(days=5)))
    sweeps.ticket_sweep(db)
    sweeps.ticket_sweep(db)
    assert _count(db, FollowUp, FollowUp.case_id == case.id, FollowUp.reason.contains(f"[ticket:{t.key}]")) == 1


def test_delivery_sweep_enqueues_validation_once(db, make_case, users):
    from resolve.pm import prd as prdmod
    case = make_case(status="in_delivery", type="feature")
    prd = prdmod.create_prd(db, case.id, "x")
    prd.approved_version = 1
    prd.status = "approved"
    db.add(Ticket(case_id=case.id, prd_id=prd.id, key=f"RES-D{uuid.uuid4().hex[:6]}", kind="story", title="t",
                  description="", acceptance_criteria=[], status="done"))
    db.flush()
    sweeps.delivery_sweep(db)
    sweeps.delivery_sweep(db)
    assert _count(db, Job, Job.case_id == case.id, Job.type == "validation_run") == 1


# ------------------------------------------------------------------ PR merged → validation
class FakeGitHost:
    def __init__(self, merged=True, state="closed"):
        self.merged, self.state = merged, state

    def get_pull_request(self, number):
        return {"number": number, "url": f"http://gitea/pulls/{number}", "state": self.state,
                "merged": self.merged, "merged_at": "2026-12-13T10:00:00Z"}


def _case_with_pr(db, make_case, status="awaiting_approval"):
    case = make_case(status=status, type="bug")
    n = random.randint(1000, 999999)
    db.add(FixAttempt(case_id=case.id, attempt_no=1, branch=f"resolve/case-{case.number}-attempt-1", result="passed",
                      pr_url=f"http://gitea:3000/resolve-bot/collectpro/pulls/{n}"))
    db.flush()
    return case, n


def test_pr_merged_enqueues_validation_idempotently(db, make_case):
    case, n = _case_with_pr(db, make_case)
    adapters = SimpleNamespace(git_host=FakeGitHost(merged=True))
    sweeps.pr_sweep(db, adapters)
    sweeps.pr_sweep(db, adapters)
    assert case.status == "in_delivery"
    jobs_ = db.execute(select(Job).where(Job.case_id == case.id, Job.type == "validation_run")).scalars().all()
    assert len(jobs_) == 1 and jobs_[0].payload["kind"] == "repro_rerun" and jobs_[0].payload["pr_number"] == n
    assert _audits(db, case.id, "pr.merged") == 1


def test_pr_closed_unmerged_hands_back_to_agent(db, make_case):
    case, n = _case_with_pr(db, make_case)
    adapters = SimpleNamespace(git_host=FakeGitHost(merged=False, state="closed"))
    sweeps.pr_sweep(db, adapters)
    sweeps.pr_sweep(db, adapters)
    assert _count(db, Job, Job.idempotency_key == f"pr_closed:{case.id}:{n}") == 1
    assert _audits(db, case.id, "pr.closed_unmerged") == 1


# ------------------------------------------------------------------ validation outcomes
def test_validation_fail_reopens(db, make_case):
    case = make_case(status="validating", type="bug")
    validation.record(db, case, "repro_rerun", "fail", {"summary": "acceptance failed on main"})
    assert validation.evaluate(db, case) == "fail"
    assert case.status == "reopened"
    job = db.execute(select(Job).where(Job.case_id == case.id, Job.type == "agent_turn")).scalars().all()
    assert job and job[-1].payload["trigger"] == "validation" and job[-1].payload["result"] == "fail"


def test_validation_pass_resolves_and_schedules_auto_close(db, make_case):
    case = make_case(status="validating", type="bug")
    validation.record(db, case, "repro_rerun", "pass", {"summary": "all green"})
    assert validation.evaluate(db, case) == "pass"
    assert case.status == "resolved"
    assert _count(db, Job, Job.case_id == case.id, Job.type == "case_auto_close") == 1


def test_confirm_resolution_false_reopens(db, make_case, users):
    case = make_case(status="resolved", type="bug")
    out = validation.record_confirmation(db, case, resolved=False, comment="still wrong for 11-30",
                                         user_id=users["requester"].id)
    assert out["result"] == "fail" and case.status == "reopened"
    assert _audits(db, case.id, "case.reopened") == 1


def test_confirm_resolution_true_closes(db, make_case, users):
    case = make_case(status="resolved", type="bug")
    validation.record_confirmation(db, case, resolved=True, comment=None, user_id=users["requester"].id)
    assert case.status == "closed"


# ------------------------------------------------------------------ quiet hours
IST = timedelta(hours=5, minutes=30)


@pytest.mark.parametrize("ist_hm,quiet", [((20, 59), False), ((21, 0), True), ((23, 30), True), ((3, 0), True),
                                          ((7, 59), True), ((8, 0), False), ((12, 0), False)])
def test_quiet_hours_window(ist_hm, quiet):
    t = datetime(2026, 12, 13, *ist_hm, tzinfo=UTC) - IST
    assert notifier_mod.in_quiet_hours(t) is quiet


def test_next_send_time_defers_to_8am_ist():
    late = datetime(2026, 12, 13, 22, 0, tzinfo=UTC) - IST       # 22:00 IST
    early = datetime(2026, 12, 14, 6, 0, tzinfo=UTC) - IST       # 06:00 IST
    eight_next = datetime(2026, 12, 14, 8, 0, tzinfo=UTC) - IST
    assert notifier_mod.next_send_time(late) == eight_next
    assert notifier_mod.next_send_time(early) == eight_next
    noon = datetime(2026, 12, 13, 12, 0, tzinfo=UTC) - IST
    assert notifier_mod.next_send_time(noon) == noon


def test_notify_email_deferred_in_quiet_hours(db, make_case, users, monkeypatch):
    case = make_case()
    later = datetime.now(UTC) + timedelta(hours=6)
    monkeypatch.setattr(notifier_mod, "next_send_time", lambda now=None: later)
    notifier_mod.BuiltinNotifier().notify(users["requester"].id, "t", "b", case_id=case.id, email=True, db=db)
    mail = db.execute(select(Notification).where(Notification.case_id == case.id,
                                                 Notification.channel == "email")).scalar_one()
    job = db.execute(select(Job).where(Job.idempotency_key == f"send_email:{mail.id}")).scalar_one()
    assert abs((job.run_at - later).total_seconds()) < 1 and job.payload["deferred_for_quiet_hours"] is True
    assert _audits(db, case.id, "notification.deferred") == 1
    in_app = _count(db, Notification, Notification.case_id == case.id, Notification.channel == "in_app")
    assert in_app == 1  # the in-app notification is not delayed


# ------------------------------------------------------------------ recurrence
def test_recurrence_threshold_creates_problem_case(db, make_case):
    from resolve.agent.case_index import CaseEmbedding
    from resolve.knowledge import recurrence
    rng = random.Random()
    base = [rng.gauss(0, 1) for _ in range(384)]
    tag = uuid.uuid4().hex[:6]
    members = []
    for i in range(3):
        c = make_case(status="closed", type="bug", title=f"WhatsApp reminders failing {tag} #{i}")
        c.closed_at = datetime.now(UTC) - timedelta(days=i + 1)
        db.add(CaseEmbedding(case_id=c.id, embedding=[x + rng.gauss(0, 0.01) for x in base]))
        members.append(c.id)
    db.flush()
    recurrence.recurrence_sweep(db)
    sig = db.execute(select(recurrence.RecurrenceSignal).where(
        recurrence.RecurrenceSignal.case_ids.contains(members))).scalar_one()
    assert sig.status == "raised" and sig.count == 3
    problem = db.get(Case, sig.problem_case_id)
    assert problem.title.startswith("Recurring: ") and problem.type == "bug"
    assert _count(db, Job, Job.case_id == problem.id, Job.type == "agent_turn") == 1
    recurrence.recurrence_sweep(db)  # idempotent: no second problem case
    assert _count(db, Case, Case.title == problem.title) == 1


def test_recurrence_below_threshold_does_nothing(db, make_case):
    from resolve.agent.case_index import CaseEmbedding
    from resolve.knowledge import recurrence
    rng = random.Random()
    base = [rng.gauss(0, 1) for _ in range(384)]
    ids = []
    for i in range(2):
        c = make_case(status="closed", type="bug", title=f"pair {uuid.uuid4().hex[:6]}")
        c.closed_at = datetime.now(UTC)
        db.add(CaseEmbedding(case_id=c.id, embedding=base))
        ids.append(c.id)
    db.flush()
    recurrence.recurrence_sweep(db)
    assert db.execute(select(recurrence.RecurrenceSignal).where(
        recurrence.RecurrenceSignal.case_ids.contains(ids))).scalar_one_or_none() is None
