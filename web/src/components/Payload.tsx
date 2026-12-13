import { useState } from "react";

/** Expandable payload viewer: SQL result tables, log lines, code snippets or pretty JSON. */
export function Payload({ value, kind }: { value: unknown; kind?: string }) {
  if (value == null || (typeof value === "object" && Object.keys(value as object).length === 0)) {
    return <p className="text-xs text-slate-500">No payload.</p>;
  }
  const v = value as Record<string, unknown>;
  // SQL-like {columns, rows}
  const table = findTable(v);
  if (table) return <ResultTable columns={table.columns} rows={table.rows} />;
  // Log records
  const logs = findLogs(v);
  if (logs) {
    return (
      <pre className="max-h-80 overflow-auto rounded bg-slate-950 p-2 text-xs leading-5 text-slate-100">
        {logs.map((l, i) => <div key={i}>{formatLog(l)}</div>)}
      </pre>
    );
  }
  if (kind === "code" && typeof v.content === "string") {
    return <pre className="max-h-80 overflow-auto rounded bg-slate-950 p-2 text-xs leading-5 text-slate-100">{v.content}</pre>;
  }
  return <JsonBlock value={value} />;
}

export function JsonBlock({ value }: { value: unknown }) {
  return (
    <pre className="max-h-80 overflow-auto rounded bg-slate-100 p-2 text-xs leading-5 dark:bg-slate-950">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function findTable(v: Record<string, unknown>): { columns: string[]; rows: unknown[][] } | null {
  const cands = [v, v.result, v.output, v.data] as unknown[];
  for (const c of cands) {
    if (c && typeof c === "object" && Array.isArray((c as { columns?: unknown }).columns) && Array.isArray((c as { rows?: unknown }).rows)) {
      const t = c as { columns: string[]; rows: unknown[] };
      const rows = t.rows.map((r) => (Array.isArray(r) ? r : t.columns.map((col) => (r as Record<string, unknown>)?.[col])));
      return { columns: t.columns, rows };
    }
  }
  return null;
}

function findLogs(v: Record<string, unknown>): Record<string, unknown>[] | null {
  for (const key of ["records", "logs", "lines", "hits"]) {
    const arr = v[key];
    if (Array.isArray(arr) && arr.length && typeof arr[0] === "object" && arr[0] && ("msg" in arr[0] || "event" in arr[0])) {
      return arr as Record<string, unknown>[];
    }
  }
  return null;
}

function formatLog(l: Record<string, unknown>): string {
  const { ts, level, service, event, msg, ...rest } = l;
  const extra = Object.keys(rest).length ? " " + JSON.stringify(rest.fields ?? rest) : "";
  return `${ts ?? ""} ${level ?? ""} ${service ?? ""} ${event ?? ""} ${msg ?? ""}${extra}`;
}

export function ResultTable({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, 25);
  return (
    <div className="max-h-80 overflow-auto rounded border border-slate-200 dark:border-slate-800">
      <table className="min-w-full text-xs">
        <thead className="sticky top-0 bg-slate-100 dark:bg-slate-800">
          <tr>{columns.map((c) => <th key={c} className="px-2 py-1 text-left font-semibold">{c}</th>)}</tr>
        </thead>
        <tbody>
          {shown.map((r, i) => (
            <tr key={i} className="border-t border-slate-100 dark:border-slate-800">
              {r.map((cell, j) => <td key={j} className="px-2 py-1 font-mono">{cell === null ? "∅" : String(cell)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > 25 && (
        <button className="w-full py-1 text-xs text-indigo-600" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${rows.length} rows`}
        </button>
      )}
    </div>
  );
}
