"""GET /metrics — operational KPIs for the metrics dashboard (Session 4, `metrics.read`).

All figures are computed on read with SQL aggregates (demo scale; no materialised views).
Window semantics: `from`/`to` filter cases by `created_at`, and LLM/tool/approval activity by its own
`created_at`. Pending approvals and dead jobs are point-in-time (not windowed). The standing
"Knowledge maintenance" system case is excluded from case-based figures.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from resolve.api.deps import get_db
from resolve.core.models import User
from resolve.core.rbac import require

router = APIRouter(tags=["metrics"])

MAINTENANCE_TITLE = "Knowledge maintenance (stale or conflicting items)"
# Phrases produced by the ask_user redundancy guard (agent/tools/conversation.py).
REDUNDANT_PATTERNS = ("%already answered%", "%looks answered%", "%duplicates an earlier question%")


class DurationStats(BaseModel):
    count: int
    median_s: float | None = None
    p90_s: float | None = None


class LatencyByPurpose(BaseModel):
    purpose: str
    calls: int
    p50_ms: float | None = None
    p95_ms: float | None = None
    cost_usd: float
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int


class DeadJob(BaseModel):
    id: str
    type: str
    case_id: str | None = None
    last_error: str | None = None
    updated_at: datetime


class MetricsOut(BaseModel):
    window_from: datetime
    window_to: datetime
    cases_total: int
    cases_by_status: dict[str, int]
    cases_by_type: dict[str, int]
    resolved_cases: int
    autonomy_rate: float | None
    autonomy_breakdown: dict[str, int]
    time_to_first_response: DurationStats
    time_to_classification: DurationStats
    time_to_resolution: DurationStats
    reopen_rate: float | None
    reopened_cases: int
    approvals_pending: int
    approvals_oldest_pending_age_s: float | None
    classification_override_rate: float | None
    classification_overrides: int
    classified_cases: int
    questions_asked_total: int
    questions_per_case: float | None
    redundant_question_rejections: int
    llm_calls: int
    llm_errors: int
    cost_total_usd: float
    cost_per_case_avg_usd: float | None
    cost_per_case_p90_usd: float | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cache_hit_ratio: float | None
    llm_latency_by_purpose: list[LatencyByPurpose]
    tool_calls: int
    tool_errors: int
    tool_denied: int
    tool_error_rate: float | None
    dead_jobs: int
    dead_jobs_recent: list[DeadJob]
    feedback_down_votes: int
    feedback_up_votes: int


def _ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def _durations(db: Session, sql: str, params: dict[str, Any]) -> DurationStats:
    row = db.execute(text(f"""
        WITH d AS ({sql})
        SELECT count(*), percentile_cont(0.5) WITHIN GROUP (ORDER BY secs),
               percentile_cont(0.9) WITHIN GROUP (ORDER BY secs)
        FROM d WHERE secs IS NOT NULL
    """), params).one()
    return DurationStats(count=row[0], median_s=_f(row[1]), p90_s=_f(row[2]))


def _f(v: Any) -> float | None:
    return round(float(v), 3) if v is not None else None


@router.get("/metrics", response_model=MetricsOut)
def get_metrics(
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    db: Session = Depends(get_db, scope="function"),
    _user: User = Depends(require("metrics.read")),
) -> MetricsOut:
    now = datetime.now(UTC)
    window_to = to or now
    window_from = from_ or (window_to - timedelta(days=30))
    p = {"f": window_from, "t": window_to, "mt": MAINTENANCE_TITLE}
    # Cases in the window (CTE reused by most queries).
    wc = "SELECT id, created_at, status, type, cost_usd FROM cases WHERE created_at >= :f AND created_at < :t AND title <> :mt"

    by_status = dict(db.execute(text(f"SELECT status, count(*) FROM ({wc}) c GROUP BY status"), p).all())
    by_type = dict(db.execute(text(f"SELECT type, count(*) FROM ({wc}) c GROUP BY type"), p).all())
    cases_total = sum(by_status.values())

    # ---- resolution / autonomy -------------------------------------------------------------
    resolved_sql = f"""
        SELECT c.id, min(a.ts) AS resolved_at FROM ({wc}) c
        JOIN audit_events a ON a.case_id = c.id AND a.action = 'case.status_changed' AND a.payload->>'to' = 'resolved'
        GROUP BY c.id
    """
    autonomy = db.execute(text(f"""
        WITH r AS ({resolved_sql})
        SELECT
          count(*) AS resolved,
          count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM escalations e WHERE e.case_id = r.id)) AS no_escalation,
          count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM escalations e WHERE e.case_id = r.id)
                           AND EXISTS (SELECT 1 FROM fix_attempts f WHERE f.case_id = r.id AND f.pr_url IS NOT NULL)) AS via_agent_pr,
          count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM escalations e WHERE e.case_id = r.id)
                           AND EXISTS (SELECT 1 FROM evidence v WHERE v.case_id = r.id AND v.kind = 'config')) AS via_config,
          count(*) FILTER (WHERE EXISTS (SELECT 1 FROM escalations e WHERE e.case_id = r.id)) AS escalated
        FROM r
    """), p).one()
    resolved, autonomous, via_pr, via_config, escalated = autonomy
    autonomy_breakdown = {
        "autonomous": autonomous,
        "via_agent_pr": via_pr,
        "via_config": via_config,
        "via_explanation_or_other": max(autonomous - via_pr - via_config, 0),
        "escalated": escalated,
    }

    ttfr = _durations(db, f"""
        SELECT EXTRACT(EPOCH FROM (min(m.created_at) - c.created_at)) AS secs FROM ({wc}) c
        JOIN messages m ON m.case_id = c.id AND m.author_type = 'agent' GROUP BY c.id, c.created_at
    """, p)
    ttc = _durations(db, f"""
        SELECT EXTRACT(EPOCH FROM (min(k.created_at) - c.created_at)) AS secs FROM ({wc}) c
        JOIN classifications k ON k.case_id = c.id GROUP BY c.id, c.created_at
    """, p)
    ttr = _durations(db, f"""
        SELECT EXTRACT(EPOCH FROM (r.resolved_at - c.created_at)) AS secs
        FROM ({resolved_sql}) r JOIN cases c ON c.id = r.id
    """, p)

    reopened = db.execute(text(f"""
        SELECT count(DISTINCT c.id) FROM ({wc}) c JOIN audit_events a ON a.case_id = c.id
        WHERE a.action = 'case.status_changed' AND a.payload->>'to' = 'reopened'
    """), p).scalar() or 0

    # ---- approvals (point in time) ---------------------------------------------------------
    pending, oldest = db.execute(text(
        "SELECT count(*), EXTRACT(EPOCH FROM (now() - min(created_at))) FROM approvals WHERE status = 'pending'"
    )).one()

    # ---- classification overrides ----------------------------------------------------------
    classified = db.execute(text(
        f"SELECT count(DISTINCT k.case_id) FROM ({wc}) c JOIN classifications k ON k.case_id = c.id"), p).scalar() or 0
    overrides = db.execute(text(f"""
        SELECT count(DISTINCT fb.case_id) FROM ({wc}) c JOIN feedback fb ON fb.case_id = c.id
        WHERE fb.target_type = 'classification' AND fb.verdict = 'correction'
    """), p).scalar() or 0

    # ---- questions -------------------------------------------------------------------------
    q_total = db.execute(text(
        f"SELECT count(*) FROM ({wc}) c JOIN open_questions q ON q.case_id = c.id"), p).scalar() or 0
    redundant = db.execute(text("""
        SELECT count(*) FROM tool_calls WHERE tool_name = 'ask_user' AND status = 'error'
          AND created_at >= :f AND created_at < :t
          AND (output_summary ILIKE :r1 OR output_summary ILIKE :r2 OR output_summary ILIKE :r3)
    """), {**p, "r1": REDUNDANT_PATTERNS[0], "r2": REDUNDANT_PATTERNS[1], "r3": REDUNDANT_PATTERNS[2]}).scalar() or 0

    # ---- LLM cost / tokens / latency -------------------------------------------------------
    llm = db.execute(text("""
        SELECT count(*), count(*) FILTER (WHERE status = 'error'), coalesce(sum(cost_usd), 0),
               coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0),
               coalesce(sum(cache_read_tokens), 0), coalesce(sum(cache_write_tokens), 0)
        FROM llm_calls WHERE created_at >= :f AND created_at < :t
    """), p).one()
    n_llm, n_llm_err, cost_total, tin, tout, tcr, tcw = llm
    cost_case = db.execute(text(f"""
        SELECT avg(cost_usd), percentile_cont(0.9) WITHIN GROUP (ORDER BY cost_usd)
        FROM ({wc}) c WHERE cost_usd > 0
    """), p).one()
    lat_rows = db.execute(text("""
        SELECT purpose, count(*),
               percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms),
               percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms),
               coalesce(sum(cost_usd), 0), coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0),
               coalesce(sum(cache_read_tokens), 0)
        FROM llm_calls WHERE created_at >= :f AND created_at < :t GROUP BY purpose ORDER BY purpose
    """), p).all()

    # ---- tools / jobs / feedback -----------------------------------------------------------
    tc = dict(db.execute(text(
        "SELECT status, count(*) FROM tool_calls WHERE created_at >= :f AND created_at < :t GROUP BY status"), p).all())
    n_tc = sum(tc.values())
    # Jobs cancelled by `python -m resolve.seed.demo reset` are parked as dead with a marker; not failures.
    dead_where = "status = 'dead' AND coalesce(last_error, '') NOT LIKE 'cancelled: demo_reset%'"
    dead_count = db.execute(text(f"SELECT count(*) FROM jobs WHERE {dead_where}")).scalar() or 0
    dead_rows = db.execute(text(
        f"SELECT id, type, case_id, last_error, updated_at FROM jobs WHERE {dead_where} ORDER BY updated_at DESC LIMIT 10"
    )).all()
    fb = dict(db.execute(text(
        "SELECT verdict, count(*) FROM feedback WHERE created_at >= :f AND created_at < :t GROUP BY verdict"), p).all())

    return MetricsOut(
        window_from=window_from, window_to=window_to,
        cases_total=cases_total, cases_by_status=by_status, cases_by_type=by_type,
        resolved_cases=resolved, autonomy_rate=_ratio(autonomous, resolved), autonomy_breakdown=autonomy_breakdown,
        time_to_first_response=ttfr, time_to_classification=ttc, time_to_resolution=ttr,
        reopen_rate=_ratio(reopened, resolved), reopened_cases=reopened,
        approvals_pending=pending or 0, approvals_oldest_pending_age_s=_f(oldest),
        classification_override_rate=_ratio(overrides, classified), classification_overrides=overrides,
        classified_cases=classified,
        questions_asked_total=q_total, questions_per_case=_ratio(q_total, cases_total),
        redundant_question_rejections=redundant,
        llm_calls=n_llm, llm_errors=n_llm_err, cost_total_usd=float(cost_total),
        cost_per_case_avg_usd=_f(cost_case[0]), cost_per_case_p90_usd=_f(cost_case[1]),
        input_tokens=tin, output_tokens=tout, cache_read_tokens=tcr, cache_write_tokens=tcw,
        cache_hit_ratio=_ratio(tcr, tcr + tin),
        llm_latency_by_purpose=[
            LatencyByPurpose(purpose=r[0], calls=r[1], p50_ms=_f(r[2]), p95_ms=_f(r[3]), cost_usd=float(r[4]),
                             input_tokens=r[5], output_tokens=r[6], cache_read_tokens=r[7])
            for r in lat_rows
        ],
        tool_calls=n_tc, tool_errors=tc.get("error", 0), tool_denied=tc.get("denied", 0),
        tool_error_rate=_ratio(tc.get("error", 0), n_tc),
        dead_jobs=dead_count,
        dead_jobs_recent=[DeadJob(id=str(r[0]), type=r[1], case_id=str(r[2]) if r[2] else None,
                                  last_error=(r[3] or "")[:500] or None, updated_at=r[4]) for r in dead_rows],
        feedback_down_votes=fb.get("down", 0), feedback_up_votes=fb.get("up", 0),
    )
