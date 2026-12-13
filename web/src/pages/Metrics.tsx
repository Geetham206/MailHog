import { useState } from "react";
import { Link } from "react-router-dom";
import { useMetrics } from "../api/hooks";
import { fmtDuration, fmtInt, fmtPct, fmtUsd, humanize } from "../lib/format";
import { HBarChart } from "../components/Charts";
import { Card, cx, ErrorBox, inputCls, Spinner } from "../components/ui";

const RANGES = [
  { key: "1", label: "24 h", days: 1 },
  { key: "7", label: "7 days", days: 7 },
  { key: "30", label: "30 days", days: 30 },
  { key: "90", label: "90 days", days: 90 },
];

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export default function MetricsPage() {
  const [range, setRange] = useState("30");
  const [from] = useState(() => new Date());
  const days = RANGES.find((r) => r.key === range)!.days;
  const fromIso = new Date(from.getTime() - days * 86400_000).toISOString();
  const q = useMetrics({ from: fromIso });
  const m = q.data;

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-xl font-semibold">Metrics</h1>
        <label className="flex items-center gap-2 text-sm">Window
          <select className={cx(inputCls, "w-32")} value={range} onChange={(e) => setRange(e.target.value)}>
            {RANGES.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
          </select>
        </label>
      </div>
      {q.isLoading && <Spinner label="Computing…" />}
      <ErrorBox error={q.error} />
      {m && (
        <div className="space-y-5">
          <section aria-label="Outcomes" className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
            <Tile label="Cases" value={fmtInt(m.cases_total)} hint={`${m.resolved_cases} resolved`} />
            <Tile label="Autonomy rate" value={fmtPct(m.autonomy_rate)} hint="resolved without escalation" />
            <Tile label="Reopen rate" value={fmtPct(m.reopen_rate)} hint={`${m.reopened_cases} reopened`} />
            <Tile label="Override rate" value={fmtPct(m.classification_override_rate)} hint={`${m.classification_overrides} of ${m.classified_cases} classified`} />
            <Tile label="Approvals pending" value={fmtInt(m.approvals_pending)} hint={m.approvals_oldest_pending_age_s != null ? `oldest ${fmtDuration(m.approvals_oldest_pending_age_s)}` : "none waiting"} />
            <Tile label="Dead jobs" value={fmtInt(m.dead_jobs)} hint="need human attention" />
          </section>
          <section aria-label="Speed" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Tile label="First response (median)" value={fmtDuration(m.time_to_first_response.median_s)} hint={`p90 ${fmtDuration(m.time_to_first_response.p90_s)}`} />
            <Tile label="Classification (median)" value={fmtDuration(m.time_to_classification.median_s)} hint={`p90 ${fmtDuration(m.time_to_classification.p90_s)}`} />
            <Tile label="Resolution (median)" value={fmtDuration(m.time_to_resolution.median_s)} hint={`p90 ${fmtDuration(m.time_to_resolution.p90_s)}`} />
            <Tile label="Questions / case" value={m.questions_per_case != null ? m.questions_per_case.toFixed(1) : "—"} hint={`${m.redundant_question_rejections} redundant blocked`} />
            <Tile label="Tool error rate" value={fmtPct(m.tool_error_rate, 1)} hint={`${m.tool_errors} errors · ${m.tool_denied} denied of ${fmtInt(m.tool_calls)}`} />
            <Tile label="LLM errors" value={fmtInt(m.llm_errors)} hint={`of ${fmtInt(m.llm_calls)} calls`} />
          </section>
          <section aria-label="Cost" className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label="LLM cost (window)" value={fmtUsd(m.cost_total_usd)} />
            <Tile label="Cost per case" value={fmtUsd(m.cost_per_case_avg_usd)} hint={`p90 ${fmtUsd(m.cost_per_case_p90_usd)}`} />
            <Tile label="Cache-hit ratio" value={fmtPct(m.cache_hit_ratio)} hint="cache_read ÷ (cache_read + input)" />
            <Tile label="Tokens" value={fmtInt(m.input_tokens + m.output_tokens + m.cache_read_tokens)} hint={`${fmtInt(m.output_tokens)} output · ${fmtInt(m.cache_read_tokens)} cached`} />
          </section>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card><HBarChart title="Cases by status" data={Object.entries(m.cases_by_status).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ label: humanize(k), value: v }))} /></Card>
            <Card><HBarChart title="Cases by type" data={Object.entries(m.cases_by_type).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ label: humanize(k), value: v }))} /></Card>
            <Card>
              <HBarChart title="How resolved cases were resolved" data={[
                { label: "Agent PR (reviewed)", value: m.autonomy_breakdown.via_agent_pr ?? 0 },
                { label: "Approved config change", value: m.autonomy_breakdown.via_config ?? 0 },
                { label: "Explanation / other", value: m.autonomy_breakdown.via_explanation_or_other ?? 0 },
                { label: "Escalated to people", value: m.autonomy_breakdown.escalated ?? 0 },
              ]} />
            </Card>
            <Card>
              <HBarChart title="LLM latency by purpose (ms)" seriesLabel="p50" series2Label="p95"
                data={m.llm_latency_by_purpose.map((r) => ({ label: r.purpose, value: r.p50_ms ?? 0 }))}
                series2={m.llm_latency_by_purpose.map((r) => r.p95_ms ?? 0)} />
            </Card>
            <Card><HBarChart title="LLM cost by purpose" data={m.llm_latency_by_purpose.map((r) => ({ label: r.purpose, value: r.cost_usd, display: fmtUsd(r.cost_usd, 3) }))} /></Card>
            <Card title="Dead jobs">
              {m.dead_jobs_recent.length === 0 ? <p className="text-sm text-slate-500">None. 👍</p> : (
                <ul className="space-y-2 text-sm">
                  {m.dead_jobs_recent.map((j) => (
                    <li key={j.id} className="rounded border border-rose-200 p-2 dark:border-rose-900">
                      <div className="font-mono text-xs">{j.type} · {j.id.slice(0, 8)}{j.case_id && <> · <Link className="text-indigo-600" to={`/cases/${j.case_id}`}>case</Link></>}</div>
                      <div className="text-xs text-slate-600 dark:text-slate-400">{j.last_error}</div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <p className="text-xs text-slate-500">Window {new Date(m.window_from).toLocaleString()} → {new Date(m.window_to).toLocaleString()}. Pending approvals and dead jobs are current totals.</p>
        </div>
      )}
    </div>
  );
}
