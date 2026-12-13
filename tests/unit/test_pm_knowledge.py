"""Layer 2 — PM domain (versions, decision locks, conflicts, tickets) and knowledge search."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from resolve.core import approvals, llm
from resolve.core.enums import Role
from resolve.core.models import Approval, Decision, KnowledgeItem, PrdVersion, Ticket
from resolve.knowledge import search as ksearch
from resolve.pm import conflicts, decisions, prd as prdmod, ticket_gen

PRD_V2 = {
    "problem": "Field teams cannot download reports.",
    "functional_requirements": [
        {"id": "FR-1", "text": "Export the daily collections report as CSV.", "decision_codes": []},
        {"id": "FR-3", "text": "Export includes customer phone numbers.", "decision_codes": ["D-1"]},
    ],
}


def _approved_group(db, case, subject, roles, users):
    gid = approvals.request_approval(db, case_id=case.id, subject_type=subject, subject_id=None, payload={},
                                     required_roles=roles)
    for row in db.execute(select(Approval).where(Approval.group_id == gid)).scalars():
        approvals.decide(db, row.id, users[row.required_role], "approve", "ok")
    return gid


@pytest.fixture
def prd_with_agreed(db, make_case, users):
    case = make_case(status="prd_drafting", type="feature")
    prd = prdmod.create_prd(db, case.id, "Report export")
    d1 = decisions.propose(db, prd.id, None, "Exports include full customer phone numbers.", users["ops_manager"].id)
    prdmod.new_version(db, prd.id, PRD_V2, "draft", None)
    gid = _approved_group(db, case, "decision", [Role.product_manager, Role.ops_manager], users)
    decisions.agree(db, d1.id, gid)
    return case, prd, d1


# ------------------------------------------------------------------ versions + locks
def test_new_version_is_immutable_copy(db, make_case):
    case = make_case(status="prd_drafting")
    prd = prdmod.create_prd(db, case.id, "x")
    v2 = prdmod.new_version(db, prd.id, {"problem": "p1"}, "first", None)
    v3 = prdmod.new_version(db, prd.id, {"goals": ["g"]}, "second", None)
    v1 = prdmod.get_version(db, prd.id, 1)
    assert (v1.version, v2.version, v3.version) == (1, 2, 3)
    assert v1.content["problem"] == "" and v2.content.get("goals") == [] and v3.content["problem"] == "p1"
    assert prd.current_version == 3
    with pytest.raises(prdmod.PrdError):
        prdmod.new_version(db, prd.id, {"problem": "p1"}, "no-op", None)
    rows = db.execute(select(PrdVersion).where(PrdVersion.prd_id == prd.id)).scalars().all()
    assert sorted(r.version for r in rows) == [1, 2, 3]


def test_agreed_decision_violation(db, prd_with_agreed):
    _, prd, d1 = prd_with_agreed
    assert d1.status == "agreed"
    before = prd.current_version
    with pytest.raises(prdmod.AgreedDecisionViolation) as ei:
        prdmod.new_version(db, prd.id, {"functional_requirements": [{"id": "FR-3", "text": "Masked phones."}]},
                           "edit", None)
    assert ei.value.codes == ["D-1"]
    with pytest.raises(prdmod.AgreedDecisionViolation):
        prdmod.new_version(db, prd.id, {"functional_requirements": [{"id": "FR-3", "_delete": True}]}, "rm", None)
    assert prd.current_version == before
    # unrelated edits are still allowed
    prdmod.new_version(db, prd.id, {"functional_requirements": [{"id": "FR-1", "text": "CSV and XLSX."}]}, "ok",
                       None)


def test_section_lock(db, make_case, users):
    case = make_case(status="prd_drafting")
    prd = prdmod.create_prd(db, case.id, "x")
    prdmod.new_version(db, prd.id, {"rollout": "Pilot in West-2 first."}, "draft", None)
    d = decisions.propose(db, prd.id, "rollout", "Pilot in West-2 first.", None)
    decisions.agree(db, d.id, _approved_group(db, case, "decision", [Role.product_manager], users))
    with pytest.raises(prdmod.AgreedDecisionViolation):
        prdmod.new_version(db, prd.id, {"rollout": "Big bang."}, "edit", None)


def test_supersede_keeps_old_decision(db, prd_with_agreed, users):
    case, prd, d1 = prd_with_agreed
    with pytest.raises(decisions.DecisionError):
        decisions.supersede(db, d1.id, "Masked phones", authorized_by=users["requester"])
    gid = _approved_group(db, case, "conflict_resolution", [Role.product_manager, Role.compliance_officer], users)
    new = decisions.supersede(db, d1.id, "Exports mask phone numbers.", gid)
    db.refresh(d1)
    assert d1.status == "superseded" and d1.superseded_by_id == new.id
    assert new.supersedes_id == d1.id and new.status == "agreed" and new.code == "D-2"
    assert db.get(Decision, d1.id).statement.startswith("Exports include")  # history kept forever


def _ticket(db, case, prd, key_suffix, section, status="todo"):
    t = Ticket(case_id=case.id, prd_id=prd.id, key=f"RES-T{uuid.uuid4().hex[:8]}", kind="story",
               title=f"ticket {key_suffix}", description="", acceptance_criteria=[], status=status,
               prd_section=section)
    db.add(t)
    db.flush()
    return t


def test_conflict_raise_blocks_dependents_and_resolve_unblocks(db, prd_with_agreed, users):
    case, prd, d1 = prd_with_agreed
    dep = _ticket(db, case, prd, "fr3", "functional_requirements/FR-3", status="in_progress")
    indep = _ticket(db, case, prd, "fr1", "functional_requirements/FR-1")
    v_before = prd.current_version
    content_before = prdmod.current_content(db, prd)
    c = conflicts.raise_conflict(db, prd_id=prd.id, decision_id=d1.id,
                                 statement="Exports must never contain unmasked phone numbers.",
                                 raised_by_user_id=users["compliance_officer"].id, explanation="contradiction",
                                 knowledge=[])
    db.refresh(d1), db.refresh(dep), db.refresh(indep)
    assert d1.status == "contested" and dep.status == "blocked" and indep.status == "todo"
    # PRD content not edited (only a re-render version for the banner)
    assert prdmod.current_content(db, prd) == content_before and prd.current_version == v_before + 1
    # idempotent raise
    assert conflicts.raise_conflict(db, prd_id=prd.id, decision_id=d1.id,
                                    statement="Exports must never contain unmasked phone numbers.",
                                    raised_by_user_id=users["compliance_officer"].id, knowledge=[]).id == c.id
    # contested decisions lock too
    with pytest.raises(prdmod.AgreedDecisionViolation):
        prdmod.new_version(db, prd.id, {"functional_requirements": [{"id": "FR-3", "text": "x"}]}, "e", None)
    # resolver without permission refused
    with pytest.raises(conflicts.ConflictPermissionError):
        conflicts.resolve(db, c.id, "mask", "r", users["requester"], new_statement="mask")
    res = conflicts.resolve(db, c.id, "mask", "compliance wins", users["product_manager"],
                            new_statement="Exports mask phone numbers; click-to-call in app.")
    db.refresh(d1), db.refresh(dep)
    assert res["kept"] is False and res["previous_decision"] == "D-1" and res["decision"] == "D-2"
    assert d1.status == "superseded" and dep.status == "in_progress"
    assert res["prd_version"] > v_before + 1
    fr3 = next(f for f in prdmod.current_content(db, prd)["functional_requirements"] if f["id"] == "FR-3")
    assert fr3["decision_codes"] == ["D-2"]
    with pytest.raises(conflicts.ConflictError):
        conflicts.resolve(db, c.id, "keep", "again", users["product_manager"])


def test_conflict_keep_reaffirms(db, prd_with_agreed, users):
    _, prd, d1 = prd_with_agreed
    c = conflicts.raise_conflict(db, prd_id=prd.id, decision_id=d1.id, statement="No phones.",
                                 raised_by_user_id=users["compliance_officer"].id, knowledge=[])
    conflicts.resolve(db, c.id, "keep", "exception granted", users["eng_lead"])
    db.refresh(d1)
    assert d1.status == "agreed"


def test_tickets_only_from_approved_version(db, make_case, users, monkeypatch):
    case = make_case(status="prd_review")
    prd = prdmod.create_prd(db, case.id, "x")
    prdmod.new_version(db, prd.id, {"problem": "approved problem",
                                    "functional_requirements": [{"id": "FR-1", "text": "approved FR"}]}, "v2", None)
    with pytest.raises(ticket_gen.TicketGenError, match="approved"):
        ticket_gen.generate(db, prd)
    prd.approved_version = 2
    prd.status = "approved"
    prdmod.new_version(db, prd.id, {"functional_requirements": [{"id": "FR-2", "text": "UNAPPROVED FR"}]}, "v3",
                       None)
    seen = {}

    def fake_parse(**kw):
        seen["msg"] = kw["messages"][0]["content"]
        return ticket_gen.GenPlan.model_validate({
            "epic_title": "E", "epic_description": "d",
            "stories": [{"ref": "s1", "title": "S1", "description": "d", "story_id": "US-1",
                         "prd_section": "functional_requirements/FR-1", "acceptance_criteria": [],
                         "suggested_assignee_role": "engineer", "depends_on": [], "tasks": []}]})

    monkeypatch.setattr(llm, "parse", fake_parse)
    out = ticket_gen.generate(db, prd)
    assert out["prd_version"] == 2
    assert "approved FR" in seen["msg"] and "UNAPPROVED FR" not in seen["msg"]
    with pytest.raises(ticket_gen.TicketGenError, match="already exist"):
        ticket_gen.generate(db, prd)


# ------------------------------------------------------------------ knowledge
def test_hybrid_search_ranks_by_combined_score(db):
    hits = ksearch.search(db, "collected amount definition SUCCESS payments net of reversals", k=8)
    assert hits
    assert [h.score for h in hits] == sorted([h.score for h in hits], reverse=True)


def test_br_fin_002_vs_v1_metrics_doc_conflict_note(db):
    from resolve.agent.tools.knowledge import conflict_note
    hits = ksearch.search(db, "collected amount definition", k=8)
    by_src = {h.source: h for h in hits}
    br = next(h for h in hits if "BR-FIN-002" in (h.title + h.source))
    v1 = next(h for s, h in by_src.items() if "dashboard_metrics_v1" in s)
    assert br.authority == 100 and v1.authority == 60 and v1.stale is True and br.stale is False
    note = conflict_note(hits)
    assert note and "authority 100" in note and "STALE" in note
    assert note.index(br.title) < note.index(v1.title)  # higher authority ranked first


def test_as_of_filter_and_stale_flag(db):
    tag = uuid.uuid4().hex[:8]   # unique words: earlier runs leave similar items in the test DB
    src = f"test:asof:{tag}"
    q_text = f"zebra retention xyzzy{tag}"
    ksearch.upsert_item(db, kind="doc", title=f"Zebra retention policy 2024 {tag}", content=q_text,
                        source=src, authority=60, owner="ops", effective_from=date(2024, 1, 1),
                        effective_to=date(2024, 12, 31))
    in_window = ksearch.search(db, q_text, as_of=date(2024, 6, 1))
    out_window = ksearch.search(db, q_text, as_of=date(2025, 6, 1))
    assert any(h.source == src for h in in_window)
    assert not any(h.source == src for h in out_window)
    hit = next(h for h in ksearch.search(db, q_text) if h.source == src)
    assert hit.stale is True  # effective_to in the past
    today = date.today()
    assert ksearch.is_stale(today - timedelta(days=1), None, today)
    assert not ksearch.is_stale(today + timedelta(days=1), None, today)
    assert not ksearch.is_stale(None, None, today)


def test_upsert_is_idempotent_by_source(db):
    src = f"test:upsert:{uuid.uuid4()}"
    a = ksearch.upsert_item(db, kind="doc", title="t1", content="c1", source=src, authority=60, owner=None,
                            effective_from=None)
    b = ksearch.upsert_item(db, kind="doc", title="t2", content="c2", source=src, authority=60, owner=None,
                            effective_from=None)
    assert a == b and db.get(KnowledgeItem, a).title == "t2"


def test_kinds_filter(db):
    hits = ksearch.search(db, "calling hours compliance", kinds=["business_rule"])
    assert hits and all(h.kind == "business_rule" for h in hits)


# ------------------------------------------------------------------ TF-7: concurrent PRD writers
def test_new_version_rereads_prd_after_lock(db, make_case):
    """Regression (TF-7): two add_alternative calls in one tool batch each loaded the PRD, then wrote version
    current+1 from a stale identity-map copy → UniqueViolation on (prd_id, version). The writer must re-read the
    PRD after taking the PRD lock."""
    from resolve.core.db import SessionLocal
    from resolve.core.models import Prd
    case = make_case(status="prd_drafting", text="Field teams need an export.")
    p = prdmod.create_prd(db, case.id, "Export")
    db.commit()
    stale = SessionLocal()
    try:
        cached = stale.get(Prd, p.id)                         # session A caches current_version = 1
        assert cached.current_version == 1
        other = SessionLocal()
        try:
            prdmod.new_version(other, p.id, {"problem": "Agents lose network."}, "writer B")
            other.commit()                                    # B commits version 2
        finally:
            other.close()
        v = prdmod.new_version(stale, p.id, {"alternatives": [{"option": "Offline app", "pros": [], "cons": [],
                                                                "why_not": "slow"}]}, "writer A")
        stale.commit()
        assert v.version == 3
        assert stale.get(Prd, p.id).current_version == 3
    finally:
        stale.close()


# ------------------------------------------------------------------ TF-10: demo epochs do not leak into the next
def test_demo_reset_forgets_scenario_knowledge_and_duplicates(db, make_case, users, monkeypatch):
    """Regression (TF-10): knowledge learned from a previous demo run (resolution record, approved PRD) and the
    previous run's closed case were found again in the next epoch — S-1 could be linked as a duplicate of the
    last demo's S-1 or told the bug was "already fixed". Reset removes scenario knowledge; duplicate search skips
    cases closed by a reset."""
    from resolve.agent import registry
    from resolve.agent.tools.classification import DupJudgement
    from resolve.core import audit
    from resolve.core.models import Case
    from resolve.knowledge.search import upsert_item
    from resolve.seed.demo import reset as demo_reset

    registry.load_tools()
    tag = uuid.uuid4().hex[:8]
    text = f"Zorblax {tag} quarterly penguin ledger mismatch on the Quokka {tag} screen."   # unique: top-5 search
    old_demo = make_case(status="investigating", title=text, text=text)
    real = make_case(status="investigating", title=text, text=text)
    audit.record(db, actor_type="system", actor_id=None, action="demo.scenario_loaded", case_id=old_demo.id,
                 payload={"scenario": "s1"})
    upsert_item(db, kind="resolved_bug", title="Demo fix", content="fixed in a demo", source=f"resolution:CASE-{old_demo.number}",
                authority=40, owner="engineering", effective_from=date(2026, 12, 1))
    upsert_item(db, kind="resolved_bug", title="Real fix", content="fixed for real", source=f"resolution:CASE-{real.number}",
                authority=40, owner="engineering", effective_from=date(2026, 12, 1))
    db.commit()
    removed = demo_reset._retire_demo_knowledge()
    assert removed == [f"resolution:CASE-{old_demo.number}"]
    assert not db.execute(select(KnowledgeItem).where(KnowledgeItem.source == f"resolution:CASE-{old_demo.number}")).first()
    assert db.execute(select(KnowledgeItem).where(KnowledgeItem.source == f"resolution:CASE-{real.number}")).first()

    db.get(Case, old_demo.id).status = "closed"
    audit.record(db, actor_type="system", actor_id=None, action="demo.reset", case_id=old_demo.id, payload={"epoch": 1})
    new = make_case(status="gathering", title=text, text=text)
    db.commit()
    monkeypatch.setattr(llm, "parse", lambda **kw: DupJudgement(same_problem=True, confidence=0.9, reason="same"))
    out = registry.execute(case_id=new.id, job_id=None, acting_user_id=new.requester_id, tool_use_id="t1",
                           name="find_similar_cases", raw_input={"text": text, "include_closed_days": 90},
                           turn=registry.TurnState())
    found = str(out.model_text)
    assert f"CASE-{real.number}" in found
    assert f"CASE-{old_demo.number}" not in found


def test_sweeps_ignore_cases_closed_by_demo_reset(db, make_case, monkeypatch):
    """Regression (TF-10): the learning sweep re-wrote resolution records for cases a demo reset had closed
    (undoing the reset's cleanup on every tick), and recurrence clustering turned repeated demo runs into
    "Recurring: …" problem cases."""
    from resolve.core import audit
    from resolve.knowledge import recurrence, resolution_records
    from resolve.core.models import Case
    tag = uuid.uuid4().hex[:8]
    c = make_case(status="closed", type="bug", title=f"Demo-only gizmo {tag} total wrong")
    db.get(Case, c.id).closed_at = datetime.now(UTC)
    audit.record(db, actor_type="system", actor_id=None, action="demo.reset", case_id=c.id, payload={"epoch": 1})
    db.commit()
    called = []
    monkeypatch.setattr(resolution_records, "on_case_resolved", lambda db, case, **kw: called.append(case.id))
    resolution_records.learning_sweep(db)
    assert c.id not in called
    meta, _pairs = recurrence._pairs(db, datetime.now(UTC) - timedelta(days=1))
    assert c.id not in meta


def test_closure_writes_resolution_record_with_llm_fallback(db, make_case, monkeypatch):
    """F-1: closing a bug writes a searchable resolved_bug record (even when the summary model is unavailable),
    and a config/ops case writes a runbook; re-running is idempotent by source."""
    from resolve.core import llm
    from resolve.core.models import AuditEvent, KnowledgeItem
    from resolve.knowledge import resolution_records as rr

    def boom(**kw):
        raise llm.LLMError("no credentials")
    monkeypatch.setattr(llm, "parse", boom)
    tag = uuid.uuid4().hex[:8]
    bug = make_case(status="closed", type="bug", title=f"Quux {tag} totals off by one day")
    ops = make_case(status="closed", type="config_ops", title=f"Quux {tag} calls blocked after 7 PM")
    first = rr.on_case_resolved(db, bug)
    assert first and rr.on_case_resolved(db, bug) == first          # idempotent by source
    assert rr.on_case_resolved(db, ops)
    db.flush()
    kinds = {k.source: k.kind for k in db.query(KnowledgeItem).filter(
        KnowledgeItem.source.in_([rr.source_for(bug), rr.source_for(ops)]))}
    assert kinds == {rr.source_for(bug): "resolved_bug", rr.source_for(ops): "runbook"}
    assert db.query(AuditEvent).filter(AuditEvent.case_id == bug.id,
                                       AuditEvent.action == "knowledge.resolution_recorded").count() == 2
    hits = ksearch.search(db, f"Quux {tag} totals off by one day")
    assert any(h.source == rr.source_for(bug) for h in hits)
    assert rr.on_case_resolved(db, make_case(status="closed", type="feature")) is None
