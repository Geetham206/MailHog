"""Reproduce and fix tools (C-3, C-6, C-7, S-5): fix attempts in isolated git worktrees, tests in an
isolated container, failure triage, and enforced "revisit your assumptions" between attempts."""

from __future__ import annotations

import json
import re
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from resolve.agent.common import add_evidence
from resolve.agent.registry import ToolContext, ToolError, ToolResult, tool
from resolve.core import case_state
from resolve.core.enums import AuthorType, CaseStatus, EvidenceKind, FixResult, ToolTier
from resolve.core.models import FixAttempt, Hypothesis
from resolve.core.settings import get_settings
from resolve.integrations.code_repo import PathOutsideRepo
from resolve.integrations.gitutil import GitError

TEST_OUTPUT_CHARS = 8000
STALE_MARK = "[stale: files changed after this run]"


def _attempts(ctx: ToolContext) -> list[FixAttempt]:
    return list(ctx.db.execute(select(FixAttempt).where(FixAttempt.case_id == ctx.case_id)
                               .order_by(FixAttempt.attempt_no)).scalars())


def _attempt(ctx: ToolContext, attempt_id: UUID | None) -> FixAttempt:
    if attempt_id:
        a = ctx.db.get(FixAttempt, attempt_id)
        if a is None or a.case_id != ctx.case_id:
            raise ToolError("fix attempt not found on this case")
        return a
    rows = _attempts(ctx)
    if not rows:
        raise ToolError("no fix attempt yet: call start_fix_attempt first")
    return rows[-1]


def _workspace(ctx: ToolContext, attempt: FixAttempt):
    if ctx.adapters.workspace is None:
        raise ToolError("workspace adapter is not configured")
    try:
        return ctx.adapters.workspace.open(ctx.case_id, attempt.attempt_no)
    except FileNotFoundError as exc:
        raise ToolError(str(exc)) from exc


def _was_run(a: FixAttempt) -> bool:
    return a.test_command is not None


def _needs_analysis(a: FixAttempt) -> bool:
    return _was_run(a) and a.result != FixResult.passed.value and not a.failure_analysis


# ---------------------------------------------------------------- start
class StartFixIn(BaseModel):
    hypothesis_ids: list[UUID] = Field(description="Hypotheses this attempt addresses (at least one).")
    plan: str = Field(description="What you will change and how you will prove it (repro test first).")


def _start_precondition(ctx: ToolContext, inp: StartFixIn) -> str | None:
    rows = _attempts(ctx)
    limit = get_settings().agent_max_fix_attempts
    if len(rows) >= limit:
        return (f"fix attempt limit reached ({len(rows)}/{limit}). Do not try again: escalate with the "
                "investigation report (escalate), explaining what each attempt taught you.")
    pending = [a for a in rows if _needs_analysis(a)]
    if pending:
        a = pending[-1]
        return (f"attempt {a.attempt_no} failed and has no analysis. Call record_attempt_analysis(attempt_id="
                f"{a.id}) first: what the failure tells you and which assumption it refuted.")
    return None


@tool(name="start_fix_attempt", tier=ToolTier.sandbox_write, input_model=StartFixIn, precondition=_start_precondition,
      timeout_s=180,
      description="Start a fix attempt: creates a fresh git worktree on branch resolve/case-<n>-attempt-<k> from "
                  "origin/main. Refused after AGENT_MAX_FIX_ATTEMPTS, or while the previous failed attempt has no "
                  "recorded analysis.")
def start_fix_attempt(ctx: ToolContext, inp: StartFixIn) -> ToolResult:
    if not inp.hypothesis_ids:
        raise ToolError("name at least one hypothesis this attempt addresses")
    for hid in inp.hypothesis_ids:
        h = ctx.db.get(Hypothesis, hid)
        if h is None or h.case_id != ctx.case_id:
            raise ToolError(f"hypothesis {hid} not found on this case")
    if ctx.adapters.workspace is None:
        raise ToolError("workspace adapter is not configured")
    attempt_no = len(_attempts(ctx)) + 1
    try:
        ws = ctx.adapters.workspace.create(ctx.case_id, attempt_no)
    except (GitError, OSError) as exc:
        # Graceful degradation (S4, T-8): the git host / workspace is unavailable. Record the attempt as an
        # infrastructure error (committed, visible in the UI) and give the model a clear escalation path.
        fa = FixAttempt(case_id=ctx.case_id, attempt_no=attempt_no, branch=f"(not created) attempt {attempt_no}",
                        hypothesis_ids=inp.hypothesis_ids, result=FixResult.error.value,
                        test_output=f"Plan: {inp.plan}",
                        failure_analysis=f"infrastructure: could not create the worktree — {str(exc)[:500]}")
        ctx.db.add(fa)
        ctx.db.flush()
        ctx.emit("investigation.updated", {"fix_attempt_id": str(fa.id), "attempt_no": attempt_no, "error": True})
        return ToolResult(is_error=True, content={
            "attempt_id": str(fa.id), "error": "git_host_unavailable", "detail": str(exc)[:500],
            "next": "This is an infrastructure failure, not evidence about the bug. Do not retry in a loop: tell "
                    "the requester the fix is delayed and escalate to eng_lead with the investigation so far "
                    "(escalate), or retry once later if the error looks transient."})
    fa = FixAttempt(case_id=ctx.case_id, attempt_no=attempt_no, branch=ws.branch, hypothesis_ids=inp.hypothesis_ids,
                    result=FixResult.error.value, test_output=f"Plan: {inp.plan}")
    ctx.db.add(fa)
    ctx.db.flush()
    case = ctx.case
    moved = None
    if case.status != CaseStatus.fixing.value and case_state.can_transition(case.status, CaseStatus.fixing):
        case_state.transition(ctx.db, case, CaseStatus.fixing, actor_type=AuthorType.agent.value,
                              reason=f"fix attempt {attempt_no} started")
        ctx.turn.note("status_changed")
        moved = CaseStatus.fixing.value
    ctx.emit("investigation.updated", {"fix_attempt_id": str(fa.id), "attempt_no": attempt_no, "branch": ws.branch})
    return ToolResult(content={"attempt_id": str(fa.id), "attempt_no": attempt_no, "branch": ws.branch,
                               "base_sha": ws.base_sha, "status": moved or case.status,
                               "next": "write a failing repro test (write_repro_test), run_tests to see it fail, "
                                       "then fix (write_file) and run_tests again"})


# ---------------------------------------------------------------- write
class WriteIn(BaseModel):
    path: str = Field(description="Repo-relative path inside the worktree.")
    content: str = Field(description="Full new file content.")
    attempt_id: UUID | None = Field(description="Defaults to the latest attempt.")


def _write(ctx: ToolContext, inp: WriteIn, *, repro: bool) -> ToolResult:
    attempt = _attempt(ctx, inp.attempt_id)
    if attempt.pr_url:
        raise ToolError("this attempt already has a pull request; start a new attempt for further changes")
    if repro and not inp.path.replace("\\", "/").startswith("tests/"):
        raise ToolError("repro tests go under tests/ (e.g. tests/test_case_<n>_repro.py)")
    ws = _workspace(ctx, attempt)
    try:
        info = ws.write_file(inp.path, inp.content)
    except (PathOutsideRepo, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    if _was_run(attempt) and STALE_MARK not in (attempt.test_output or ""):
        attempt.result = FixResult.error.value if attempt.result == FixResult.passed.value else attempt.result
        attempt.test_output = f"{STALE_MARK}\n{attempt.test_output or ''}"
    attempt.diff = ws.diff()
    ctx.db.flush()
    if repro:
        add_evidence(ctx.db, ctx.case_id, kind=EvidenceKind.test, summary=f"Repro test written: {info['path']}",
                     payload={"path": info["path"], "attempt_no": attempt.attempt_no, "content": inp.content[:8000]},
                     tool_call_id=ctx.tool_call_id)
    return ToolResult(content={**info, "attempt_no": attempt.attempt_no, "diff_stat": ws.diff_stat()})


@tool(name="write_repro_test", tier=ToolTier.sandbox_write, input_model=WriteIn, eager_input_streaming=True,
      description="Write a test under tests/ in the current fix worktree that reproduces the bug (it should fail "
                  "before the fix).")
def write_repro_test(ctx: ToolContext, inp: WriteIn) -> ToolResult:
    return _write(ctx, inp, repro=True)


@tool(name="write_file", tier=ToolTier.sandbox_write, input_model=WriteIn, eager_input_streaming=True,
      description="Write a file (full content) in the current fix worktree. Only the worktree is writable.")
def write_file(ctx: ToolContext, inp: WriteIn) -> ToolResult:
    return _write(ctx, inp, repro=False)


# ---------------------------------------------------------------- run tests
class RunTestsIn(BaseModel):
    selection: str | None = Field(description="pytest args for the unit run (default: all of tests/). The "
                                              "acceptance suite always runs too.")
    attempt_id: UUID | None


def _changed_test_files(diff_text: str) -> set[str]:
    return {m for m in re.findall(r"^\+\+\+ b/(tests/\S+\.py)$", diff_text or "", flags=re.M)}


def triage(report, changed_tests: set[str]) -> tuple[str, list[dict]]:
    if report.infrastructure_error:
        return "infrastructure", []
    per = []
    modules = {t.removesuffix(".py").replace("/", ".") for t in changed_tests}
    for f in report.failures:
        classname = f.test.split("::", 1)[0]
        if f.suite == "acceptance":
            cat = "acceptance_failure"
        elif any(classname == m or classname.startswith(m + ".") or m in f.test for m in modules):
            cat = "assertion_in_target"
        else:
            cat = "regression_elsewhere"
        per.append({**f.model_dump(), "triage": cat})
    cats = {p["triage"] for p in per}
    if not per:
        return "none", per
    for overall in ("regression_elsewhere", "acceptance_failure", "assertion_in_target"):
        if overall in cats:
            return overall, per
    return "assertion_in_target", per


HINTS = {
    "none": "All tests passed.",
    "assertion_in_target": "Only the repro/target tests fail: the fix is incomplete or the test encodes a wrong "
                           "expectation. Re-check the hypothesis against the evidence.",
    "regression_elsewhere": "Existing tests outside your repro now fail: the change broke other behaviour. Read the "
                            "failures before changing anything else.",
    "acceptance_failure": "A finance/compliance acceptance test fails (you can see results, not its source). It "
                          "encodes business rules — read the failure message: it often reveals an uncovered cause "
                          "(a refuted assumption).",
    "infrastructure": "The test run itself failed (container/timeout), not the tests. It was re-run once "
                      "automatically; if it still fails, escalate rather than changing code.",
}


@tool(name="run_tests", tier=ToolTier.sandbox_write, input_model=RunTestsIn, timeout_s=360,
      description="Run the unit tests (selection) plus the acceptance suite for the current fix worktree in an "
                  "isolated container (no network). Returns structured failures with a triage hint.")
def run_tests(ctx: ToolContext, inp: RunTestsIn) -> ToolResult:
    attempt = _attempt(ctx, inp.attempt_id)
    ws = _workspace(ctx, attempt)
    if ctx.adapters.test_runner is None:
        raise ToolError("test runner adapter is not configured")
    report = ctx.adapters.test_runner.run(str(ws.path), selection=inp.selection, include_acceptance=True)
    reran = False
    if report.infrastructure_error:
        reran = True
        report = ctx.adapters.test_runner.run(str(ws.path), selection=inp.selection, include_acceptance=True)
    diff = ws.diff()
    hint, failures = triage(report, _changed_test_files(diff))
    if report.infrastructure_error:
        result = FixResult.error.value
    elif report.failed or report.errors or report.passed == 0:
        result = FixResult.failed.value
    else:
        result = FixResult.passed.value
    summary = {"passed": report.passed, "failed": report.failed, "errors": report.errors, "skipped": report.skipped,
               "duration_s": report.duration_s, "suites": report.suites,
               "infrastructure_error": report.infrastructure_error}
    output_text = json.dumps({**summary, "failures": failures[:20]}, default=str)[:TEST_OUTPUT_CHARS - 1500]
    output_text += "\n--- raw tail ---\n" + (report.raw_tail or "")[-1400:]
    attempt.test_command = report.command
    attempt.test_output = output_text
    attempt.result = result
    attempt.diff = diff
    ctx.db.flush()
    ev = add_evidence(ctx.db, ctx.case_id, kind=EvidenceKind.test,
                      summary=(f"Attempt {attempt.attempt_no} tests: {report.passed} passed, {report.failed} failed, "
                               f"{report.errors} errors ({hint})"
                               + (f"; infra: {report.infrastructure_error}" if report.infrastructure_error else "")
                               + "".join(f"; FAIL {f['test']}: {f['message'][:120]}" for f in failures[:3])),
                      payload={"attempt_id": str(attempt.id), **summary, "failures": failures[:30]},
                      tool_call_id=ctx.tool_call_id)
    ctx.turn.note("new_information")
    ctx.emit("investigation.updated", {"fix_attempt_id": str(attempt.id), "result": result, "triage": hint})
    out = {"attempt_id": str(attempt.id), "attempt_no": attempt.attempt_no, "result": result, **summary,
           "failure_triage": hint, "hint": HINTS[hint], "failures": failures[:20], "auto_rerun": reran,
           "evidence_id": str(ev.id)}
    if result != FixResult.passed.value:
        out["next"] = ("Analyse the failure, then call record_attempt_analysis before starting another attempt "
                       "(you may also keep editing this attempt and re-run).")
    return ToolResult(content=out, evidence_id=ev.id)


# ---------------------------------------------------------------- analysis
class AnalysisIn(BaseModel):
    attempt_id: UUID
    failure_analysis: str = Field(description="What the failure shows and why the attempt did not work.")
    refuted_assumption: str = Field(description="The assumption this failure proved wrong (e.g. 'timezone is the "
                                                "only cause'). Say 'none' only for infrastructure failures.")


@tool(name="record_attempt_analysis", tier=ToolTier.case_write, input_model=AnalysisIn,
      description="Record why a fix attempt failed and which assumption it refuted. Required before a new attempt.")
def record_attempt_analysis(ctx: ToolContext, inp: AnalysisIn) -> ToolResult:
    a = _attempt(ctx, inp.attempt_id)
    if a.result == FixResult.passed.value and STALE_MARK not in (a.test_output or ""):
        raise ToolError("this attempt passed; nothing to analyse")
    a.failure_analysis = inp.failure_analysis
    a.refuted_assumption = inp.refuted_assumption
    ctx.db.flush()
    ctx.turn.note("new_information")
    ctx.emit("investigation.updated", {"fix_attempt_id": str(a.id), "analysis": True})
    return ToolResult(content={"attempt_id": str(a.id), "recorded": True,
                               "next": "update hypotheses/assumptions with the new evidence, then decide: another "
                                       "attempt, a different path, or escalate"})
