"""Demo scenario loaders: `python -m resolve.seed.demo load <scenario>`.

Each loader creates a case exactly the way `POST /cases` does (case + first message + watcher + audit +
SSE + `agent_turn` job) as the scenario's seed user. `s4` additionally preloads an approved PRD with an
agreed decision D-3 (agreed through *recorded* approvals — approval rows written as already decided, with
audit events — so loading it starts no approval job and no LLM call), engineering tickets, and then posts
the Compliance Lead's contradicting message, which is what the agent reacts to.

Presenter material (not read by the agent): `s1_answers.yaml`, `s5_presenter.md`.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.core import audit, case_state, events, jobs
from resolve.core.db import session_scope
from resolve.core.enums import (
    ApprovalStatus,
    ApprovalSubject,
    AuthorType,
    CaseStatus,
    CaseType,
    PrdStatus,
    Role,
)
from resolve.core.models import Approval, Case, CaseWatcher, Classification, Message, Prd, User

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Scenario:
    title: str
    requester: str
    text: str
    notes: str = ""


DASHBOARD = "The collection dashboard is showing incorrect numbers."
DIALER = "The system is not allowing agents to call customers after 7 PM. Please fix this."

SCENARIOS: dict[str, Scenario] = {
    "s1": Scenario("S-1 ambiguous bug (BUG-DASH-1)", "requester@resolve.local", DASHBOARD,
                   "Presenter answers: s1_answers.yaml"),
    "s2": Scenario("S-2 ambiguous requirement (AGENT-PROD)", "opshead@resolve.local",
                   "We need AI to improve agent productivity."),
    "s3a": Scenario("S-3a 7 PM calls — North (compliance branch)", "requester2@resolve.local", DIALER),
    "s3b": Scenario("S-3b 7 PM calls — West-2 (config branch, blocked from 18:00)", "requester@resolve.local", DIALER),
    "s4": Scenario("S-4 conflicting requirements (REPORT-EXPORT, agreed D-3)", "opshead@resolve.local",
                   "Field teams need an option to download collection reports so they can work their accounts "
                   "offline."),
    "s5": Scenario("S-5 failed autonomous fix (BUG-DASH-1, two stacked causes)", "requester@resolve.local", DASHBOARD,
                   "Presenter notes: s5_presenter.md"),
    "s5b": Scenario("S-5b escalation branch (DUP-PAY)", "requester@resolve.local",
                    "We are seeing duplicate collections for some accounts"),
    "wa": Scenario("WhatsApp delivery (WA-TEMPLATE, config/runbook, no ticket)", "requester@resolve.local",
                   "Customers are not receiving WhatsApp messages"),
}


def _user(db: Session, email: str) -> User:
    u = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if u is None:
        raise SystemExit(f"seed user {email} not found — did bootstrap run?")
    return u


def _title(text: str) -> str:
    return " ".join(text.split())[:80] or "(untitled)"


def create_case(db: Session, requester: User, text: str, *, run_agent: bool = True,
                source: str = "demo") -> tuple[Case, Message]:
    """Same effects as POST /cases (api/routers/cases.py)."""
    case = Case(title=_title(text), requester_id=requester.id, status=CaseStatus.new.value,
                type=CaseType.undetermined.value)
    db.add(case)
    db.flush()
    msg = Message(case_id=case.id, author_type=AuthorType.user.value, author_id=requester.id, body=text, meta={})
    db.add(msg)
    db.add(CaseWatcher(case_id=case.id, user_id=requester.id))
    db.flush()
    db.refresh(case)
    audit.record(db, actor_type=AuthorType.user.value, actor_id=requester.id, action="case.created", case_id=case.id,
                 payload={"number": case.number, "title": case.title, "message_id": str(msg.id), "source": source})
    events.publish(db, case.id, "message.created",
                   {"id": str(msg.id), "author_type": msg.author_type, "author_id": str(requester.id), "body": text})
    if run_agent:
        jobs.enqueue(db, "agent_turn", case_id=case.id, payload={"trigger": "message", "message_id": str(msg.id)},
                     idempotency_key=str(msg.id))
    return case, msg


def post_user_message(db: Session, case: Case, author: User, body: str, *, run_agent: bool = True) -> Message:
    """Same effects as POST /cases/{id}/messages."""
    if db.get(CaseWatcher, (case.id, author.id)) is None:
        db.add(CaseWatcher(case_id=case.id, user_id=author.id))
    msg = Message(case_id=case.id, author_type=AuthorType.user.value, author_id=author.id, body=body, meta={})
    db.add(msg)
    db.flush()
    audit.record(db, actor_type=AuthorType.user.value, actor_id=author.id, action="message.created",
                 case_id=case.id, payload={"message_id": str(msg.id), "source": "demo"})
    events.publish(db, case.id, "message.created",
                   {"id": str(msg.id), "author_type": msg.author_type, "author_id": str(author.id), "body": body})
    if run_agent:
        jobs.enqueue(db, "agent_turn", case_id=case.id, payload={"trigger": "message", "message_id": str(msg.id)},
                     idempotency_key=str(msg.id))
    return msg


def recorded_approval(db: Session, *, case: Case, subject: ApprovalSubject, subject_id: UUID | None, payload: dict,
                      approvers: list[User], comment: str, decided_at: datetime) -> UUID:
    """An approval group whose rows are already approved — a recorded (historical) approval, audited."""
    group_id = uuid4()
    for u in approvers:
        row = Approval(group_id=group_id, case_id=case.id, subject_type=subject.value, subject_id=subject_id,
                       payload=payload, required_role=u.role, approver_id=u.id, status=ApprovalStatus.approved.value,
                       comment=comment, due_at=decided_at + timedelta(hours=24), decided_at=decided_at)
        db.add(row)
        db.flush()
        audit.record(db, actor_type=AuthorType.user.value, actor_id=u.id, action="approval.decided", case_id=case.id,
                     payload={"approval_id": str(row.id), "group_id": str(group_id), "subject_type": subject.value,
                              "required_role": u.role, "decision": "approved", "approver_id": str(u.id),
                              "comment": comment, "recorded": True, "source": "demo"})
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="approval.group_completed",
                 case_id=case.id, payload={"group_id": str(group_id), "outcome": "approved", "recorded": True})
    return group_id


# ---------------------------------------------------------------- S-4 preload
D3 = "The export includes full customer phone numbers so field teams can call from the sheet."
COMPLIANCE_MESSAGE = (
    "Exports must never contain unmasked customer phone numbers. Masking phone numbers in anything that leaves "
    "the collections workspace is a PII policy requirement — please make sure the report export follows it."
)


def _s4_content() -> dict:
    from resolve.pm.prd import EMPTY_CONTENT

    c = copy.deepcopy(EMPTY_CONTENT)
    c.update({
        "problem": "Field collection teams cannot take account lists offline. Today supervisors copy rows from "
                   "the dashboard into spreadsheets by hand (≈40 min per supervisor per day) and the copies go stale.",
        "goals": ["Let field teams download their own allocation as a spreadsheet in one click",
                  "Remove manual copying of report rows"],
        "non_goals": ["Scheduled / emailed exports", "Exports for other teams' allocations"],
        "personas": [{"name": "Field collection agent", "count": 120, "pain": "No offline list of accounts to visit"},
                     {"name": "Collections supervisor", "count": 14, "pain": "Builds lists by hand every morning"}],
        "current_state": {"description": "GET /reports lists PDF reports only; export_supported is false.",
                          "baseline_metrics": [{"name": "Manual list preparation time", "value": "40 min/day",
                                                "source": "Ops Head interview"}]},
        "proposed_solution": "Add an Export button on the Reports page producing CSV/XLSX for the user's team "
                             "allocation, generated on demand.",
        "alternatives": [{"option": "Share the dashboard as PDF", "pros": ["No build"], "cons": ["Not sortable"],
                          "why_not": "Field teams need to filter and annotate"}],
        "user_stories": [{"id": "US-1", "as_a": "field agent", "i_want": "to download my allocation",
                          "so_that": "I can plan visits offline"}],
        "functional_requirements": [
            {"id": "FR-1", "text": "Export as CSV or XLSX from the Reports page, generated on demand.",
             "decision_codes": ["D-1"]},
            {"id": "FR-2", "text": "An export contains only accounts allocated to the user's team.",
             "decision_codes": ["D-2"]},
            {"id": "FR-3", "text": "Each exported row includes the customer's full phone number.",
             "decision_codes": ["D-3"]},
        ],
        "non_functional_requirements": [{"id": "NFR-1", "category": "performance",
                                         "text": "An export of 5,000 rows completes in under 10 seconds."}],
        "edge_cases": ["Team with no allocated accounts", "Very large allocations (> 50k rows)"],
        "acceptance_criteria": [
            {"id": "AC-1", "given": "a field agent on the Reports page", "when": "they click Export → CSV",
             "then": "a CSV of their team's allocation downloads", "story_id": "US-1"},
            {"id": "AC-2", "given": "an exported file", "when": "it is opened",
             "then": "each row shows the customer's phone number (FR-3, D-3)", "story_id": "US-1"},
        ],
        "success_metrics": [{"name": "Manual list preparation time", "baseline": "40 min/day", "target": "< 5 min/day",
                             "method": "Supervisor survey", "timeframe": "4 weeks after launch"}],
        "rollout": "Pilot with West-2 for two weeks, then all teams.",
        "assumptions": [{"text": "Field agents have spreadsheet software on their phones", "status": "unverified",
                         "source": "Ops Head"}],
    })
    return c


def load_s4(db: Session, sc: Scenario, *, run_agent: bool) -> tuple[Case, dict]:
    from resolve.integrations.registry import get_adapters
    from resolve.pm import decisions
    from resolve.pm import prd as prdmod

    ops, pm, compliance = (_user(db, e) for e in ("opshead@resolve.local", "pm@resolve.local",
                                                   "compliance@resolve.local"))
    case, _ = create_case(db, ops, sc.text, run_agent=False)
    now = datetime.now(UTC)
    db.add(Classification(case_id=case.id, version=1, label=CaseType.feature.value, confidence=0.88,
                          rationale="A missing capability (no report export exists: `/reports` has "
                                    "`export_supported: false`), not a defect in existing behaviour.",
                          evidence_ids=[], alternatives=[{"label": "enhancement", "confidence": 0.12,
                                                          "would_flip_if": "an export already existed and only "
                                                                           "needed extending"}],
                          created_by="agent"))
    case.type = CaseType.feature.value
    db.flush()
    audit.record(db, actor_type=AuthorType.agent.value, actor_id=None, action="classification.created",
                 case_id=case.id, payload={"version": 1, "label": "feature", "source": "demo preload"})
    for to in (CaseStatus.gathering, CaseStatus.triaged, CaseStatus.prd_drafting, CaseStatus.prd_review):
        case_state.transition(db, case, to, actor_type=AuthorType.system.value, reason="demo preload (S-4)")

    prd = prdmod.create_prd(db, case.id, "Report export for field teams")
    d1 = decisions.propose(db, prd.id, "functional_requirements/FR-1",
                           "Exports are CSV and XLSX, generated on demand from the Reports page.", pm.id,
                           actor_type=AuthorType.user.value)
    d2 = decisions.propose(db, prd.id, "functional_requirements/FR-2",
                           "An export is limited to the requesting user's team allocation.", pm.id,
                           actor_type=AuthorType.user.value)
    d3 = decisions.propose(db, prd.id, "functional_requirements/FR-3", D3, ops.id, actor_type=AuthorType.user.value)
    prdmod.new_version(db, prd.id, {k: {"_replace": v} for k, v in _s4_content().items()},
                       "Discovery complete: requirements, decisions D-1…D-3", author=pm)

    for d, approvers in ((d1, [pm]), (d2, [pm]), (d3, [pm, ops])):
        gid = recorded_approval(db, case=case, subject=ApprovalSubject.decision, subject_id=d.id,
                                payload={"prd_id": str(prd.id), "decision_id": str(d.id), "code": d.code,
                                         "statement": d.statement, "summary": f"Agree decision {d.code}"},
                                approvers=approvers, comment="Agreed in the PRD review meeting",
                                decided_at=now - timedelta(days=3))
        decisions.agree(db, d.id, gid)

    gid = recorded_approval(db, case=case, subject=ApprovalSubject.prd_version, subject_id=prd.id,
                            payload={"prd_id": str(prd.id), "version": prd.current_version, "title": prd.title,
                                     "summary": f"Approve PRD v{prd.current_version}"},
                            approvers=[pm, ops], comment="Approved", decided_at=now - timedelta(days=3))
    prd = db.get(Prd, prd.id)
    prd.approved_version = prd.current_version
    prd.status = PrdStatus.approved.value
    db.flush()
    audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="prd.approved", case_id=case.id,
                 payload={"prd_id": str(prd.id), "version": prd.approved_version, "group_id": str(gid),
                          "recorded": True})

    tracker = get_adapters().tracker
    eng = db.execute(select(User).where(User.role == Role.engineer.value)).scalars().first()
    common = {"case_id": str(case.id), "prd_id": str(prd.id)}
    epic = tracker.create({**common, "kind": "epic", "title": "Report export for field teams",
                           "prd_section": "proposed_solution", "status": "in_progress"}, db=db,
                          actor_type=AuthorType.system.value)
    s1 = tracker.create({**common, "kind": "story", "parent": epic, "title": "CSV/XLSX export on the Reports page",
                         "prd_section": "functional_requirements/FR-1", "status": "in_progress",
                         "assignee_id": str(eng.id) if eng else None,
                         "acceptance_criteria": [{"id": "AC-1"}]}, db=db, actor_type=AuthorType.system.value)
    tracker.create({**common, "kind": "story", "parent": epic, "title": "Limit exports to the team allocation",
                    "prd_section": "functional_requirements/FR-2"}, db=db, actor_type=AuthorType.system.value)
    s3 = tracker.create({**common, "kind": "story", "parent": epic, "title": "Include phone numbers in exported rows",
                         "prd_section": "functional_requirements/FR-3", "acceptance_criteria": [{"id": "AC-2"}],
                         "links": [{"to": s1, "kind": "depends_on"}]}, db=db, actor_type=AuthorType.system.value)
    case_state.transition(db, case, CaseStatus.in_delivery, actor_type=AuthorType.system.value,
                          reason="demo preload (S-4): PRD v2 approved, tickets created")

    msg = post_user_message(db, case, compliance, COMPLIANCE_MESSAGE, run_agent=run_agent)
    return case, {"prd_id": str(prd.id), "approved_version": prd.approved_version, "agreed": [d1.code, d2.code, d3.code],
            "tickets": [epic, s1, s3], "compliance_message_id": str(msg.id)}


# ---------------------------------------------------------------- entry point
def load(key: str, *, run_agent: bool = True) -> dict:
    sc = SCENARIOS[key]
    with session_scope() as db:
        requester = _user(db, sc.requester)
        if key == "s4":
            case, extra = load_s4(db, sc, run_agent=run_agent)
        else:
            case, _ = create_case(db, requester, sc.text, run_agent=run_agent)
            extra = {}
        audit.record(db, actor_type=AuthorType.system.value, actor_id=None, action="demo.scenario_loaded",
                     case_id=case.id, payload={"scenario": key, "title": sc.title, "agent_enqueued": run_agent})
        out = {"scenario": key, "title": sc.title, "case": case.display_id, "case_id": str(case.id),
               "requester": sc.requester, "agent_turn_enqueued": run_agent, **extra}
    if sc.notes:
        out["presenter_notes"] = str(HERE / sc.notes.split(": ", 1)[-1])
    return out

