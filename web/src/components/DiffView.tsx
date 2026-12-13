import { useMemo } from "react";
import { cx } from "./ui";

/** Unified diff rendered inline (fix attempts) or side by side (PRD versions). */
export function UnifiedDiff({ diff }: { diff: string }) {
  if (!diff?.trim()) return <p className="text-sm text-slate-500">No changes.</p>;
  return (
    <pre className="max-h-[32rem] overflow-auto rounded-md border border-slate-200 bg-slate-50 text-xs leading-5 dark:border-slate-800 dark:bg-slate-950">
      {diff.split("\n").map((l, i) => (
        <div
          key={i}
          className={cx(
            "px-3 whitespace-pre",
            l.startsWith("+") && !l.startsWith("+++") && "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200",
            l.startsWith("-") && !l.startsWith("---") && "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200",
            l.startsWith("@@") && "bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300",
            (l.startsWith("diff ") || l.startsWith("+++") || l.startsWith("---")) && "font-semibold text-slate-500",
          )}
        >
          {l || " "}
        </div>
      ))}
    </pre>
  );
}

interface Row { left?: string; right?: string; kind: "same" | "del" | "add" | "chg" | "hunk" }

function toRows(diff: string): Row[] {
  const rows: Row[] = [];
  let dels: string[] = [];
  let adds: string[] = [];
  const flush = () => {
    const n = Math.max(dels.length, adds.length);
    for (let i = 0; i < n; i++) {
      const left = dels[i];
      const right = adds[i];
      rows.push({ left, right, kind: left !== undefined && right !== undefined ? "chg" : left !== undefined ? "del" : "add" });
    }
    dels = [];
    adds = [];
  };
  for (const line of diff.split("\n")) {
    if (line.startsWith("---") || line.startsWith("+++")) continue;
    if (line.startsWith("@@")) { flush(); rows.push({ left: line, right: line, kind: "hunk" }); continue; }
    if (line.startsWith("-")) { dels.push(line.slice(1)); continue; }
    if (line.startsWith("+")) { adds.push(line.slice(1)); continue; }
    flush();
    rows.push({ left: line.slice(1), right: line.slice(1), kind: "same" });
  }
  flush();
  return rows;
}

export function SideBySideDiff({ diff, leftLabel, rightLabel }: { diff: string; leftLabel: string; rightLabel: string }) {
  const rows = useMemo(() => toRows(diff ?? ""), [diff]);
  if (!diff?.trim()) return <p className="text-sm text-slate-500">These versions render identically.</p>;
  const cell = (text: string | undefined, side: "l" | "r", kind: Row["kind"]) => (
    <td
      className={cx(
        "w-1/2 whitespace-pre-wrap break-words px-2 align-top",
        kind === "hunk" && "bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300",
        side === "l" && (kind === "del" || kind === "chg") && "bg-rose-100 dark:bg-rose-950",
        side === "r" && (kind === "add" || kind === "chg") && "bg-emerald-100 dark:bg-emerald-950",
      )}
    >
      {text ?? ""}
    </td>
  );
  return (
    <div className="max-h-[36rem] overflow-auto rounded-md border border-slate-200 dark:border-slate-800">
      <table className="w-full table-fixed font-mono text-xs leading-5">
        <thead className="sticky top-0 bg-slate-100 text-left dark:bg-slate-800">
          <tr><th className="px-2 py-1">{leftLabel}</th><th className="px-2 py-1">{rightLabel}</th></tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-slate-100 dark:border-slate-900">
              {cell(r.left, "l", r.kind)}
              {cell(r.right, "r", r.kind)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
