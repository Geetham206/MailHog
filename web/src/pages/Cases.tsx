import { useState } from "react";
import { Link } from "react-router-dom";
import { useCases } from "../api/hooks";
import type { Case } from "../api/types";
import { useAuth } from "../lib/auth";
import { ago, CASE_STATUSES, CASE_TYPES, fmtUsd, humanize, STATUS_GROUPS } from "../lib/format";
import { Badge, cx, Empty, ErrorBox, inputCls, Spinner, StatusBadge, TypeBadge } from "../components/ui";

export default function CasesPage() {
  const { can } = useAuth();
  const scopes = [
    { key: "mine", label: "Mine", show: true },
    { key: "team", label: "Team", show: can("case.read.team") },
    { key: "all", label: "All", show: can("case.read.all") || can("case.read.team") },
  ].filter((s) => s.show);
  const [scope, setScope] = useState(can("case.read.all") ? "all" : "mine");
  const [status, setStatus] = useState("");
  const [type, setType] = useState("");
  const [view, setView] = useState<"board" | "list">("board");
  const q = useCases({ scope, status: status || undefined, type: type || undefined });
  const cases = q.data ?? [];

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <h1 className="mr-auto text-xl font-semibold">Cases</h1>
        <div className="flex rounded-md ring-1 ring-slate-300 dark:ring-slate-700" role="group" aria-label="Scope">
          {scopes.map((s) => (
            <button key={s.key} onClick={() => setScope(s.key)} className={cx("px-3 py-1.5 text-sm", scope === s.key ? "bg-indigo-600 text-white" : "hover:bg-slate-100 dark:hover:bg-slate-800")}>
              {s.label}
            </button>
          ))}
        </div>
        <select aria-label="Status" className={cx(inputCls, "w-44")} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Any status</option>
          {CASE_STATUSES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
        <select aria-label="Type" className={cx(inputCls, "w-40")} value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">Any type</option>
          {CASE_TYPES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
        </select>
        <div className="flex rounded-md ring-1 ring-slate-300 dark:ring-slate-700" role="group" aria-label="View">
          {(["board", "list"] as const).map((v) => (
            <button key={v} onClick={() => setView(v)} className={cx("px-3 py-1.5 text-sm capitalize", view === v ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "hover:bg-slate-100 dark:hover:bg-slate-800")}>{v}</button>
          ))}
        </div>
      </div>
      {q.isLoading && <Spinner label="Loading cases…" />}
      <ErrorBox error={q.error} />
      {!q.isLoading && cases.length === 0 && <Empty>No cases match.</Empty>}
      {view === "board" ? (
        <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-5">
          {STATUS_GROUPS.map((g) => {
            const items = cases.filter((c) => g.statuses.includes(c.status));
            return (
              <section key={g.key} className="rounded-lg bg-slate-100 p-2 dark:bg-slate-900">
                <h2 className="mb-2 flex items-center justify-between px-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  {g.label}<span>{items.length}</span>
                </h2>
                <div className="space-y-2">{items.map((c) => <CaseCard key={c.id} c={c} />)}</div>
              </section>
            );
          })}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500 dark:bg-slate-800">
              <tr><th className="px-3 py-2">Case</th><th className="px-3 py-2">Title</th><th className="px-3 py-2">Type</th><th className="px-3 py-2">Status</th><th className="px-3 py-2 text-right">Cost</th><th className="px-3 py-2 text-right">Updated</th></tr>
            </thead>
            <tbody>
              {cases.map((c) => (
                <tr key={c.id} className="border-t border-slate-100 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800">
                  <td className="px-3 py-2 font-mono text-xs"><Link className="text-indigo-600" to={`/cases/${c.id}`}>{c.display_id}</Link></td>
                  <td className="max-w-md truncate px-3 py-2">{c.title}</td>
                  <td className="px-3 py-2"><TypeBadge type={c.classification_label ?? c.type} confidence={c.classification_confidence} /></td>
                  <td className="px-3 py-2"><StatusBadge status={c.status} /></td>
                  <td className="px-3 py-2 text-right tabular-nums">{fmtUsd(c.cost_usd)}</td>
                  <td className="px-3 py-2 text-right text-xs text-slate-500">{ago(c.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function CaseCard({ c }: { c: Case }) {
  return (
    <Link to={`/cases/${c.id}`} className="block rounded-md border border-slate-200 bg-white p-2.5 text-sm shadow-sm hover:border-indigo-400 dark:border-slate-700 dark:bg-slate-800">
      <div className="flex items-center justify-between text-xs text-slate-500">
        <span className="font-mono">{c.display_id}</span>
        <span>{ago(c.updated_at)}</span>
      </div>
      <div className="mt-1 line-clamp-2 font-medium">{c.title}</div>
      <div className="mt-2 flex flex-wrap items-center gap-1">
        <TypeBadge type={c.classification_label ?? c.type} confidence={c.classification_confidence} />
        <StatusBadge status={c.status} />
        {Number(c.cost_usd) > 0 && <Badge title="LLM cost so far">{fmtUsd(c.cost_usd)}</Badge>}
      </div>
    </Link>
  );
}
