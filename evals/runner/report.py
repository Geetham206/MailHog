"""Write REPORT.md for one results folder from the <suite>_summary.json files in it."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

BANNER = {
    "scripted": ("**Mode: scripted (no LLM).** Agent turns ran in-process with scripted tool calls against the "
                 "real product (orchestrator, tools, Policy Gate, approvals, sandbox, Gitea, DB). These results "
                 "check the eval harness, the product's guard rails and the scorers end to end. They are **not** "
                 "a measurement of model quality; run `python -m evals.run --llm real` for that."),
    "real": "**Mode: real (Claude API).** Model-quality results; spend is from `llm_calls`.",
}


def _fmt(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))
    return str(v)


def write(out: Path) -> Path:
    summaries = []
    for p in sorted(out.glob("*_summary.json")):
        summaries.append(json.loads(p.read_text(encoding="utf-8")))
    modes = {s.get("llm", "real") for s in summaries}
    lines = [f"# Eval results — {out.name if out.name not in ('scripted', 'real') else out.parent.name}", "",
             f"_Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} by `evals/runner/report.py`._", ""]
    for m in sorted(modes):
        lines += [BANNER.get(m, m), ""]
    lines += ["| Suite | Metric | Threshold | Value (mean) | Spread (min–max, σ) | Runs | Pass |",
              "|---|---|---|---|---|---|---|"]
    total = 0.0
    for s in summaries:
        verdict = s.get("verdict") or {}
        agg = s.get("aggregate") or {}
        shown = set()
        for metric, v in verdict.items():
            a = agg.get(metric, {})
            spread = f"{_fmt(a.get('min'))}–{_fmt(a.get('max'))}, σ {_fmt(a.get('stdev'))}" if a else "–"
            ok = {True: "✅", False: "❌", None: "n/a"}[v.get("pass")]
            lines.append(f"| {s['suite']} | {metric} | {v['threshold']} | {_fmt(v.get('value'))} | {spread} | "
                         f"{a.get('runs', s.get('repeat', 1))} | {ok} |")
            shown.add(metric)
        for metric, a in agg.items():
            if metric in shown or metric == "n":
                continue
            lines.append(f"| {s['suite']} | {metric} | – | {_fmt(a['mean'])} | {_fmt(a['min'])}–{_fmt(a['max'])}, "
                         f"σ {_fmt(a['stdev'])} | {a['runs']} | – |")
        total += float((s.get("spend") or {}).get("total_usd") or 0)
    lines += ["", f"**Claude API spend for these runs:** ${total:.2f}", ""]
    for s in summaries:
        extra = s.get("summary") or {}
        notes = extra.get("notes") or []
        misses = extra.get("misses") or []
        if notes or misses:
            lines += [f"## {s['suite']}", ""]
            lines += [f"- {n}" for n in notes]
            if misses:
                lines += ["", "Misses / failures:", ""] + [f"- {m}" for m in misses[:40]]
            lines.append("")
    path = out / "REPORT.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
