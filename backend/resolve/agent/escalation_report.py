"""Investigation Report + escalation (C-9). Built from the case record, never from model memory, so the
engineer who picks it up does not have to repeat the investigation."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from resolve.agent.common import notify_role, post_message, transition_if_allowed
from resolve.core import audit, events
from resolve.core.enums import AuthorType, CaseStatus, Role
from resolve.core.models import Case, Classification, Escalation, Evidence, Fact, FixAttempt, Hypothesis, User
from resolve.core.settings import get_settings

FRAME_KEYS = ("expected_behaviour", "actual_behaviour", "scope", "impact", "time_window")


def case_url(case: Case) -> str:
    return f"{get_settings().public_web_url.rstrip('/')}/cases/{case.id}"


def _facts(db: Session, case: Case) -> dict[str, str]:
    rows = db.execute(select(Fact).where(Fact.case_id == case.id, Fact.superseded_by_id.is_(None))
                      .order_by(Fact.created_at)).scalars()
    return {f.key: f.value for f in rows}


def build_report(db: Session, case: Case, *, summary: str, recommended_next_step: str,
                 suspected_area: str | None = None, owner: str | None = None, extra: dict | None = None) -> dict:
    facts = _facts(db, case)
    requester = db.get(User, case.requester_id)
    cls = db.execute(select(Classification).where(Classification.case_id == case.id)
                     .order_by(Classification.version.desc()).limit(1)).scalar_one_or_none()
    hyps = db.execute(select(Hypothesis).where(Hypothesis.case_id == case.id)
                      .order_by(Hypothesis.created_at)).scalars().all()
    evidence = db.execute(select(Evidence).where(Evidence.case_id == case.id)
                          .order_by(Evidence.created_at)).scalars().all()
    by_h: dict = {}
    for e in evidence:
        by_h.setdefault(e.hypothesis_id, []).append({"id": str(e.id), "kind": e.kind, "summary": e.summary[:500]})
    attempts = db.execute(select(FixAttempt).where(FixAttempt.case_id == case.id)
                          .order_by(FixAttempt.attempt_no)).scalars().all()
    return {
        "case": {"id": str(case.id), "number": case.number, "title": case.title, "url": case_url(case),
                 "status": case.status, "type": case.type,
                 "requester": {"name": requester.name, "role": requester.role, "team": requester.team}
                 if requester else None},
        "summary": summary,
        "classification": {"label": cls.label, "confidence": cls.confidence, "rationale": cls.rationale}
        if cls else None,
        "expected": facts.get("expected_behaviour"),
        "actual": facts.get("actual_behaviour"),
        "scope": facts.get("scope"),
        "impact": facts.get("impact"),
        "time_window": facts.get("time_window"),
        "repro_steps": facts.get("repro_steps"),
        "facts": facts,
        "hypotheses": [{"id": str(h.id), "statement": h.statement, "status": h.status, "confidence": h.confidence,
                        "evidence": by_h.get(h.id, [])} for h in hyps],
        "unlinked_evidence": by_h.get(None, [])[-30:],
        "fix_attempts": [{"attempt_no": a.attempt_no, "branch": a.branch, "result": a.result,
                          "test_command": a.test_command, "test_output_excerpt": (a.test_output or "")[-2500:],
                          "failure_analysis": a.failure_analysis, "refuted_assumption": a.refuted_assumption,
                          "pr_url": a.pr_url} for a in attempts],
        "suspected_area": suspected_area,
        "suggested_owner": owner,
        "recommended_next_step": recommended_next_step,
        "cost_usd": float(case.cost_usd or 0),
        "generated_at": datetime.now(UTC).isoformat(),
        **(extra or {}),
    }


def render_markdown(report: dict) -> str:
    c = report["case"]
    out = [f"# Investigation Report — CASE-{c['number']}: {c['title']}", "",
           f"Case: {c['url']} · status {c['status']} · type {c['type']}"]
    if c.get("requester"):
        r = c["requester"]
        out.append(f"Requester: {r['name']} ({r['role']}, team {r['team'] or '-'})")
    out += ["", "## Summary", report["summary"] or "-"]
    if report.get("classification"):
        k = report["classification"]
        out += ["", "## Classification", f"**{k['label']}** ({k['confidence']:.2f}) — {k['rationale']}"]
    out += ["", "## Expected vs actual",
            f"- Expected: {report.get('expected') or 'not established'}",
            f"- Actual: {report.get('actual') or 'not established'}",
            f"- Scope: {report.get('scope') or '-'}",
            f"- Impact: {report.get('impact') or '-'}",
            f"- Time window: {report.get('time_window') or '-'}",
            "", "## Reproduction", report.get("repro_steps") or "No reproduction recorded."]
    out += ["", "## Hypotheses"]
    if not report["hypotheses"]:
        out.append("None recorded.")
    for h in report["hypotheses"]:
        out.append(f"- **{h['status']}** ({h['confidence']:.2f}) {h['statement']}")
        for e in h["evidence"]:
            out.append(f"  - [{e['kind']} {e['id'][:8]}] {e['summary'][:300]}")
    if report.get("unlinked_evidence"):
        out += ["", "## Other evidence"]
        out += [f"- [{e['kind']} {e['id'][:8]}] {e['summary'][:300]}" for e in report["unlinked_evidence"]]
    out += ["", "## Fix attempts"]
    if not report["fix_attempts"]:
        out.append("No fix attempted.")
    for a in report["fix_attempts"]:
        out.append(f"### Attempt {a['attempt_no']} — {a['result']} (branch `{a['branch']}`)")
        if a.get("test_command"):
            out.append(f"Tests: `{a['test_command']}`")
        if a.get("test_output_excerpt"):
            out += ["```", a["test_output_excerpt"][-1500:], "```"]
        if a.get("failure_analysis"):
            out.append(f"Analysis: {a['failure_analysis']}")
        if a.get("refuted_assumption"):
            out.append(f"Refuted assumption: {a['refuted_assumption']}")
        if a.get("pr_url"):
            out.append(f"PR: {a['pr_url']}")
    out += ["", "## Suspected area / owner",
            f"- Area: {report.get('suspected_area') or 'unknown'}",
            f"- Suggested owner: {report.get('suggested_owner') or '-'}",
            "", "## Recommended next step", report["recommended_next_step"] or "-"]
    if report.get("error"):
        out += ["", "## Platform error", "```", str(report["error"])[:3000], "```"]
    return "\n".join(out)


def create_escalation(db: Session, case: Case, *, to_role: Role, summary: str, recommended_next_step: str,
                      suspected_area: str | None = None, owner: str | None = None,
                      actor_type: AuthorType = AuthorType.agent, requester_message: str | None = None,
                      extra: dict | None = None) -> Escalation:
    report = build_report(db, case, summary=summary, recommended_next_step=recommended_next_step,
                          suspected_area=suspected_area, owner=owner, extra=extra)
    md = render_markdown(report)
    esc = Escalation(case_id=case.id, to_role=Role(to_role).value, report=report, report_markdown=md, status="open")
    db.add(esc)
    db.flush()
    audit.record(db, actor_type=actor_type.value, actor_id=None, action="case.escalated", case_id=case.id,
                 payload={"escalation_id": str(esc.id), "to_role": esc.to_role, "summary": summary[:500]})
    events.publish(db, case.id, "investigation.updated", {"escalation_id": str(esc.id), "to_role": esc.to_role})
    transition_if_allowed(db, case, CaseStatus.escalated, actor_type=actor_type.value,
                          reason=f"escalated to {esc.to_role}: {summary[:200]}")
    notify_role(db, to_role, title=f"Escalation: CASE-{case.number} needs {Role(to_role).value.replace('_', ' ')}",
                body=f"{summary[:600]}\n\nRecommended next step: {recommended_next_step[:400]}\n{case_url(case)}",
                case_id=case.id, email=True)
    post_message(db, case, requester_message or (
        f"I've handed this case to the {Role(to_role).value.replace('_', ' ')} team with a full investigation "
        f"report, so they can pick it up without starting over. What happens next: {recommended_next_step} "
        "I'll keep this case updated as they respond."), meta={"kind": "escalation", "escalation_id": str(esc.id)})
    return esc
