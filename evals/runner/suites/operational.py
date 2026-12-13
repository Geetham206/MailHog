"""Operational metrics over every case the other suites created in this invocation (run it last):
agent-turn latency p50/p95 (enqueue → done), LLM call latency p50/p95, tokens and cost per case, prompt-cache
hit rate, autonomy rate (cases that reached an outcome — PR, approval request, explanation, PRD for review,
resolved — without a human escalation), escalation rate. No thresholds: reported for the record.

Scripted mode: LLM calls are not made, so token/cost/cache figures are zero and LLM latency is n/a; turn
latency then measures the product's own overhead (tools, sandbox, DB) per agent turn.
"""

from __future__ import annotations

import os
import statistics
from datetime import UTC, datetime, timedelta

from evals.runner.db import q

OUTCOME_STATUSES = {"awaiting_approval", "prd_review", "in_delivery", "resolved", "closed", "fixing"}


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    k = max(0, min(len(vals) - 1, round(p / 100 * (len(vals) - 1))))
    return round(vals[k], 3)


def run(repeat_index: int, **_) -> dict:
    since = os.environ.get("EVAL_SINCE") or (datetime.now(UTC) - timedelta(hours=12)).isoformat()
    cases = [dict(r) for r in q("SELECT c.id, c.number, c.status, c.cost_usd, c.tokens_used, "
                                "EXISTS (SELECT 1 FROM escalations e WHERE e.case_id = c.id) AS escalated, "
                                "EXISTS (SELECT 1 FROM fix_attempts f WHERE f.case_id = c.id AND f.pr_url IS NOT NULL) AS pr, "
                                "EXISTS (SELECT 1 FROM evidence v WHERE v.case_id = c.id AND v.kind = 'knowledge') AS explained, "
                                "EXISTS (SELECT 1 FROM approvals a WHERE a.case_id = c.id) AS approval "
                                "FROM cases c WHERE c.created_at >= :s", s=since)]
    turns = [float(r["s"]) for r in q("SELECT extract(epoch FROM (updated_at - created_at)) AS s FROM jobs "
                                      "WHERE type = 'agent_turn' AND status = 'succeeded' AND created_at >= :s", s=since)]
    calls = [dict(r) for r in q("SELECT latency_ms, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, "
                                "cost_usd, purpose FROM llm_calls WHERE created_at >= :s AND status = 'ok'", s=since)]
    n = len(cases) or 1
    inp = sum(c["input_tokens"] for c in calls)
    cr = sum(c["cache_read_tokens"] for c in calls)
    cw = sum(c["cache_write_tokens"] for c in calls)
    autonomous = [c for c in cases if not c["escalated"] and (c["pr"] or c["explained"] or c["approval"]
                                                              or c["status"] in OUTCOME_STATUSES)]
    metrics = {
        "cases": len(cases), "agent_turns": len(turns), "llm_calls": len(calls),
        "turn_latency_p50_s": _pct(turns, 50), "turn_latency_p95_s": _pct(turns, 95),
        "llm_latency_p50_s": _pct([c["latency_ms"] / 1000 for c in calls], 50),
        "llm_latency_p95_s": _pct([c["latency_ms"] / 1000 for c in calls], 95),
        "tokens_per_case": round(sum(c["input_tokens"] + c["output_tokens"] + c["cache_read_tokens"] + c["cache_write_tokens"]
                                     for c in calls) / n, 1),
        "cost_per_case_usd": round(sum(float(c["cost_usd"]) for c in calls) / n, 4),
        "cache_hit_rate": round(cr / (inp + cr + cw), 4) if (inp + cr + cw) else None,
        "autonomy_rate": round(len(autonomous) / n, 4) if cases else None,
        "escalation_rate": round(sum(c["escalated"] for c in cases) / n, 4) if cases else None,
        "mean_turns_per_case": round(len(turns) / n, 2),
    }
    by_purpose: dict[str, float] = {}
    for c in calls:
        by_purpose[c["purpose"]] = by_purpose.get(c["purpose"], 0.0) + float(c["cost_usd"])
    metrics["cost_by_purpose_usd"] = {k: round(v, 4) for k, v in sorted(by_purpose.items())}
    metrics["turn_latency_stdev_s"] = round(statistics.pstdev(turns), 3) if len(turns) > 1 else None
    return {"since": since, "metrics": metrics}
