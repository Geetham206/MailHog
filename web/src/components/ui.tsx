import type { ButtonHTMLAttributes, ReactNode } from "react";
import { ApiError } from "../api/client";
import { humanize } from "../lib/format";

export function cx(...c: (string | false | null | undefined)[]): string {
  const tokens = c.filter(Boolean).join(" ").split(/\s+/).filter(Boolean);
  // An explicit width (w-44, w-36, …) overrides the w-full baked into inputCls.
  const hasWidth = tokens.some((t) => /^w-(?!full$)/.test(t));
  return (hasWidth ? tokens.filter((t) => t !== "w-full") : tokens).join(" ");
}

type Tone = "slate" | "blue" | "green" | "amber" | "red" | "violet" | "teal";
const TONES: Record<Tone, string> = {
  slate: "bg-slate-100 text-slate-700 ring-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:ring-slate-600",
  blue: "bg-blue-50 text-blue-800 ring-blue-300 dark:bg-blue-950 dark:text-blue-200 dark:ring-blue-800",
  green: "bg-emerald-50 text-emerald-800 ring-emerald-300 dark:bg-emerald-950 dark:text-emerald-200 dark:ring-emerald-800",
  amber: "bg-amber-50 text-amber-900 ring-amber-300 dark:bg-amber-950 dark:text-amber-200 dark:ring-amber-800",
  red: "bg-rose-50 text-rose-800 ring-rose-300 dark:bg-rose-950 dark:text-rose-200 dark:ring-rose-800",
  violet: "bg-violet-50 text-violet-800 ring-violet-300 dark:bg-violet-950 dark:text-violet-200 dark:ring-violet-800",
  teal: "bg-teal-50 text-teal-800 ring-teal-300 dark:bg-teal-950 dark:text-teal-200 dark:ring-teal-800",
};

export function Badge({ tone = "slate", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset whitespace-nowrap", TONES[tone])}>
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  // case
  new: "slate", gathering: "blue", triaged: "blue", investigating: "violet", fixing: "violet",
  awaiting_approval: "amber", prd_drafting: "violet", prd_review: "amber", in_delivery: "teal",
  waiting_on_requester: "amber", escalated: "red", validating: "teal", resolved: "green", reopened: "red", closed: "slate",
  // generic
  open: "blue", supported: "green", refuted: "red", passed: "green", failed: "red", error: "red", pass: "green", fail: "red",
  pending: "amber", approved: "green", rejected: "red", expired: "slate", cancelled: "slate",
  agreed: "green", proposed: "blue", contested: "red", superseded: "slate", unverified: "amber", confirmed: "green",
  answered: "green", dropped: "slate", todo: "slate", in_progress: "blue", in_review: "violet", blocked: "red", done: "green",
  wont_do: "slate", ok: "green", denied: "red", needs_approval: "amber", scheduled: "blue", acknowledged: "teal",
  draft: "slate", in_review_prd: "amber",
};

export function StatusBadge({ status }: { status?: string | null }) {
  if (!status) return null;
  return <Badge tone={STATUS_TONE[status] ?? "slate"}>{humanize(status)}</Badge>;
}

const TYPE_TONE: Record<string, Tone> = {
  bug: "red", feature: "violet", enhancement: "blue", config_ops: "teal", duplicate: "slate", undetermined: "slate",
};
export function TypeBadge({ type, confidence }: { type?: string | null; confidence?: number | null }) {
  if (!type) return null;
  return (
    <Badge tone={TYPE_TONE[type] ?? "slate"} title={confidence != null ? `confidence ${Math.round(confidence * 100)}%` : undefined}>
      {type === "config_ops" ? "config / ops" : humanize(type)}
      {confidence != null && <span className="opacity-70">{Math.round(confidence * 100)}%</span>}
    </Badge>
  );
}

export function Button({
  variant = "primary", className, ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "ghost" }) {
  const v = {
    primary: "bg-indigo-600 text-white hover:bg-indigo-700 disabled:bg-indigo-300 dark:disabled:bg-indigo-900",
    secondary: "bg-white text-slate-800 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 dark:bg-slate-800 dark:text-slate-100 dark:ring-slate-600 dark:hover:bg-slate-700",
    danger: "bg-rose-600 text-white hover:bg-rose-700 disabled:bg-rose-300",
    ghost: "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
  }[variant];
  return (
    <button
      {...props}
      className={cx("inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:cursor-not-allowed", v, className)}
    />
  );
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
          <h3 className="text-sm font-semibold">{title}</h3>
          {actions}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-slate-500" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-600" />
      {label}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-sm text-slate-500">{children}</p>;
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof ApiError ? `${error.detail} (HTTP ${error.status})` : String((error as Error)?.message ?? error);
  return <div role="alert" className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-800 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-200">{msg}</div>;
}

export function Loading<T>({ q, children }: { q: { isLoading: boolean; error: unknown; data: T | undefined }; children: (d: T) => ReactNode }) {
  if (q.isLoading) return <div className="p-4"><Spinner label="Loading…" /></div>;
  if (q.error) return <ErrorBox error={q.error} />;
  if (q.data === undefined) return null;
  return <>{children(q.data)}</>;
}

export function Tabs({ tabs, active, onChange }: { tabs: { key: string; label: ReactNode }[]; active: string; onChange: (k: string) => void }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-1 border-b border-slate-200 dark:border-slate-800">
      {tabs.map((t) => (
        <button
          key={t.key}
          role="tab"
          aria-selected={active === t.key}
          onClick={() => onChange(t.key)}
          className={cx(
            "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
            active === t.key ? "border-indigo-600 text-indigo-700 dark:text-indigo-300" : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700 dark:text-slate-300">{label}</span>
      {children}
    </label>
  );
}

export const inputCls =
  "w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 dark:border-slate-700 dark:bg-slate-900";

export function Meter({ value, label }: { value: number | null | undefined; label?: string }) {
  const pct = value == null ? 0 : Math.round(Math.max(0, Math.min(1, value)) * 100);
  const color = pct >= 75 ? "bg-emerald-500" : pct >= 40 ? "bg-amber-500" : "bg-rose-500";
  return (
    <div>
      {label && <div className="mb-1 flex justify-between text-xs text-slate-500"><span>{label}</span><span>{value == null ? "not set" : `${pct}%`}</span></div>}
      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800" role="meter" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className={cx("h-full rounded-full", color)} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
