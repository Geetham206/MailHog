import { useState } from "react";

export interface BarDatum { label: string; value: number; display?: string }

/**
 * Horizontal bar chart (magnitude). One hue for one series, no legend; values are labelled
 * directly; each row is a hover target with a tooltip; a table view is one click away.
 */
export function HBarChart({ data, title, unit, series2, series2Label, seriesLabel }: {
  data: BarDatum[]; title: string; unit?: string;
  series2?: number[]; series2Label?: string; seriesLabel?: string;
}) {
  const [table, setTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...data.map((d) => d.value), ...(series2 ?? []));
  const fmt = (v: number) => `${Number.isInteger(v) ? v.toLocaleString() : v.toFixed(1)}${unit ?? ""}`;
  return (
    <figure className="text-sm">
      <figcaption className="mb-2 flex items-center justify-between">
        <span className="font-semibold">{title}</span>
        <button className="text-xs text-indigo-600" onClick={() => setTable(!table)}>{table ? "Chart" : "Table"}</button>
      </figcaption>
      {series2 && (
        <div className="mb-2 flex gap-4 text-xs text-slate-600 dark:text-slate-300" aria-hidden>
          <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: "var(--series-1)" }} />{seriesLabel}</span>
          <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: "var(--series-2)" }} />{series2Label}</span>
        </div>
      )}
      {data.length === 0 ? (
        <p className="py-6 text-center text-xs text-slate-500">No data in this window.</p>
      ) : table ? (
        <table className="w-full text-xs">
          <thead><tr className="text-left text-slate-500"><th className="py-1">Item</th><th className="py-1 text-right">{seriesLabel ?? "Value"}</th>{series2 && <th className="py-1 text-right">{series2Label}</th>}</tr></thead>
          <tbody>{data.map((d, i) => (
            <tr key={d.label} className="border-t border-slate-100 dark:border-slate-800"><td className="py-1">{d.label}</td><td className="py-1 text-right tabular-nums">{d.display ?? fmt(d.value)}</td>{series2 && <td className="py-1 text-right tabular-nums">{fmt(series2[i] ?? 0)}</td>}</tr>
          ))}</tbody>
        </table>
      ) : (
        <div role="img" aria-label={`${title}: ${data.map((d) => `${d.label} ${d.display ?? fmt(d.value)}`).join(", ")}`} className="space-y-1.5">
          {data.map((d, i) => (
            <div key={d.label} className="relative grid grid-cols-[9rem_1fr] items-center gap-2 rounded px-1 py-0.5 hover:bg-slate-50 dark:hover:bg-slate-800/60"
              onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <span className="truncate text-xs text-slate-600 dark:text-slate-300" title={d.label}>{d.label}</span>
              <div className="space-y-0.5">
                <Bar pct={d.value / max} color="var(--series-1)" label={d.display ?? fmt(d.value)} />
                {series2 && <Bar pct={(series2[i] ?? 0) / max} color="var(--series-2)" label={fmt(series2[i] ?? 0)} />}
              </div>
              {hover === i && (
                <div className="pointer-events-none absolute right-2 top-0 z-10 -translate-y-full rounded bg-slate-900 px-2 py-1 text-xs text-white shadow">
                  {d.label}: {d.display ?? fmt(d.value)}{series2 ? ` · ${series2Label} ${fmt(series2[i] ?? 0)}` : ""}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </figure>
  );
}

function Bar({ pct, color, label }: { pct: number; color: string; label: string }) {
  return (
    <div className="flex items-center gap-2">
      <div className="h-3 rounded-r" style={{ width: `${Math.max(pct * 85, pct > 0 ? 1 : 0)}%`, background: color }} />
      <span className="text-xs tabular-nums text-slate-700 dark:text-slate-200">{label}</span>
    </div>
  );
}
