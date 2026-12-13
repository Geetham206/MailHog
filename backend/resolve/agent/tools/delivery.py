"""Delivery tool (C-8): open a pull request for a passing fix attempt. Never merges — the PR is the
human review, recorded as a `fix_pr` approval for an engineer."""

from __future__ import annotations

import json
from uuid import UUID

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import select

from resolve.agent.common import post_message
from resolve.agent.escalation_report import case_url
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.agent.tools.repro_fix import STALE_MARK, _attempt, _workspace
from resolve.core import approvals, case_state
from resolve.core.enums import (
    ApprovalSubject,
    AuthorType,
    CaseStatus,
    FixResult,
    HypothesisStatus,
    Role,
    ToolTier,
)
from resolve.core.models import Evidence, Fact, Hypothesis
from resolve.integrations.git_host import GitHostError
from resolve.integrations.gitutil import GitError


class OpenPrIn(BaseModel):
    attempt_id: UUID
    title: str = Field(description="Conventional title, e.g. 'fix(dashboard): bucket collections by IST day'.")
    changes_summary: str = Field(description="What changed and why, in a few bullet-like sentences.")
    risk: str = Field(description="What could go wrong / who is affected.")
    rollback: str = Field(description="How to roll back safely.")
    requester_update: str = Field(description="Plain-language message for the requester about the fix and the "
                                              "review step.")


def _facts(ctx: ToolContext) -> dict[str, str]:
    return {f.key: f.value for f in ctx.db.execute(
        select(Fact).where(Fact.case_id == ctx.case_id, Fact.superseded_by_id.is_(None))).scalars()}


def build_pr_body(ctx: ToolContext, attempt, inp: OpenPrIn, diff_stat: str) -> str:
    case = ctx.case
    facts = _facts(ctx)
    url = case_url(case)
    hyps = ctx.db.execute(select(Hypothesis).where(Hypothesis.case_id == ctx.case_id)
                          .order_by(Hypothesis.created_at)).scalars().all()
    supported = [h for h in hyps if h.status == HypothesisStatus.supported.value or h.id in (attempt.hypothesis_ids or [])]
    lines = [f"Resolves **CASE-{case.number}**: {case.title}", f"Case: {url}", "",
             "## Problem", case.summary or case.title, "",
             "## Expected vs actual",
             f"- **Expected:** {facts.get('expected_behaviour', 'see case')}",
             f"- **Actual:** {facts.get('actual_behaviour', 'see case')}",
             f"- **Impact:** {facts.get('impact', '-')}", "",
             "## Root cause(s)"]
    for h in supported:
        evs = ctx.db.execute(select(Evidence).where(Evidence.hypothesis_id == h.id)
                             .order_by(Evidence.created_at)).scalars().all()
        lines.append(f"- {h.statement} — *{h.status}, confidence {h.confidence:.2f}*")
        for e in evs[:6]:
            lines.append(f"  - evidence `{e.id}` ({e.kind}): {e.summary[:200]}")
    if not supported:
        lines.append("- (no hypothesis marked supported)")
    lines += ["", f"Evidence ids above refer to {url} (Investigation tab).", "",
              "## Changes", inp.changes_summary, "", "```", diff_stat.strip() or "(no diff)", "```", "",
              "## Tests"]
    try:
        out = json.loads((attempt.test_output or "").split("\n--- raw tail ---", 1)[0])
        lines.append(f"`{attempt.test_command}` → **{out.get('passed')} passed, {out.get('failed')} failed, "
                     f"{out.get('errors')} errors** in {out.get('duration_s')} s (unit + acceptance suites, isolated "
                     "container, no network).")
        for suite, c in (out.get("suites") or {}).items():
            lines.append(f"- {suite}: {c.get('tests')} tests, {c.get('failures')} failures, {c.get('errors')} errors")
    except (ValueError, AttributeError):
        lines.append(f"`{attempt.test_command}` → {attempt.result}")
    if attempt.attempt_no > 1:
        lines += ["", "## Earlier attempts"]
    from resolve.core.models import FixAttempt

    for prev in ctx.db.execute(select(FixAttempt).where(FixAttempt.case_id == ctx.case_id,
                                                        FixAttempt.attempt_no < attempt.attempt_no)
                               .order_by(FixAttempt.attempt_no)).scalars():
        lines.append(f"- Attempt {prev.attempt_no} ({prev.result}): {prev.failure_analysis or '-'}"
                     f"{' Refuted assumption: ' + prev.refuted_assumption if prev.refuted_assumption else ''}")
    lines += ["", "## Risk", inp.risk, "", "## Rollback", inp.rollback, "",
              "---", "_Opened by the Resolve agent. It does not merge or deploy: an engineer reviews and decides._"]
    return "\n".join(lines)


@tool(name="open_pull_request", tier=ToolTier.repo_write, input_model=OpenPrIn, timeout_s=180,
      description="Commit and push a PASSING fix attempt's branch and open a pull request with a full body (problem, "
                  "expected vs actual, root causes with evidence, changes, tests, risk, rollback). Requests engineer "
                  "review, moves the case to awaiting_approval and informs the requester. Ends your turn.")
def open_pull_request(ctx: ToolContext, inp: OpenPrIn) -> ToolResult:
    attempt = _attempt(ctx, inp.attempt_id)
    if attempt.result != FixResult.passed.value or STALE_MARK in (attempt.test_output or ""):
        raise ToolError("open_pull_request needs a passing test run on this attempt after the last change; run_tests "
                        "first")
    if attempt.pr_url:
        return ToolResult(content={"pr_url": attempt.pr_url, "note": "PR already open for this attempt"})
    if ctx.adapters.git_host is None:
        raise ToolError("git host adapter is not configured")
    case = ctx.case
    ws = _workspace(ctx, attempt)
    diff_stat = ws.diff_stat()
    if not diff_stat.strip():
        raise ToolError("the attempt has no changes to propose")
    body = build_pr_body(ctx, attempt, inp, diff_stat)
    sha = ws.commit(f"{inp.title}\n\nCASE-{case.number}: {case_url(case)}\nAttempt {attempt.attempt_no}.")
    try:
        ws.push()
        pr = ctx.adapters.git_host.open_pull_request(branch=ws.branch, title=inp.title, body=body)
    except (GitError, GitHostError, httpx.HTTPError) as exc:
        # Graceful degradation (S4, T-8): keep the passing attempt, record why no PR exists, escalation path.
        attempt.failure_analysis = ((attempt.failure_analysis or "") +
                                    f"\ninfrastructure: the fix passed but the PR could not be opened — {str(exc)[:400]}"
                                    ).strip()
        ctx.db.flush()
        return ToolResult(is_error=True, content={
            "error": "git_host_unavailable", "detail": str(exc)[:500], "commit": sha,
            "next": "The fix itself passed. Retry open_pull_request once later; if it fails again, escalate to "
                    "eng_lead with the attempt id so an engineer can push the branch, and tell the requester."})
    attempt.pr_url = pr["url"]
    attempt.diff = ws.diff()
    ctx.db.flush()
    group_id = approvals.request_approval(
        ctx.db, case_id=ctx.case_id, subject_type=ApprovalSubject.fix_pr, subject_id=attempt.id,
        payload={"summary": f"Review PR #{pr['number']}: {inp.title}", "pr_url": pr["url"], "pr_number": pr["number"],
                 "branch": ws.branch, "commit": sha, "attempt_id": str(attempt.id), "attempt_no": attempt.attempt_no},
        required_roles=[Role.engineer], due_in_hours=48)
    moved = None
    if case_state.can_transition(case.status, CaseStatus.awaiting_approval):
        case_state.transition(ctx.db, case, CaseStatus.awaiting_approval, actor_type=AuthorType.agent.value,
                              reason=f"PR #{pr['number']} opened for engineer review")
        ctx.turn.note("status_changed")
        moved = CaseStatus.awaiting_approval.value
    post_message(ctx.db, case, inp.requester_update.strip(),
                 meta={"kind": "pull_request", "pr_url": pr["url"], "approval_group_id": str(group_id)})
    ctx.emit("investigation.updated", {"fix_attempt_id": str(attempt.id), "pr_url": pr["url"]})
    return ToolResult(content={"pr_url": pr["url"], "pr_number": pr["number"], "branch": ws.branch, "commit": sha,
                               "review_approval_group_id": str(group_id), "status": moved or case.status},
                      end_turn=True)
