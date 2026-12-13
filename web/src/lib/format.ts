export function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function fmtTime(iso?: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

export function ago(iso?: string | null): string {
  if (!iso) return "—";
  return fmtDuration((Date.now() - new Date(iso).getTime()) / 1000) + " ago";
}

export function fmtDuration(seconds?: number | null): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m`;
  const h = s / 3600;
  if (h < 48) return `${h.toFixed(h < 10 ? 1 : 0)}h`;
  return `${(h / 24).toFixed(1)}d`;
}

export function fmtUsd(v?: number | string | null, digits = 2): string {
  if (v === null || v === undefined || v === "") return "—";
  return `$${Number(v).toFixed(digits)}`;
}

export function fmtPct(v?: number | null, digits = 0): string {
  if (v === null || v === undefined) return "—";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtInt(v?: number | null): string {
  if (v === null || v === undefined) return "—";
  return v.toLocaleString();
}

export function humanize(s?: string | null): string {
  if (!s) return "";
  return s.replace(/_/g, " ");
}

export const STATUS_GROUPS: { key: string; label: string; statuses: string[] }[] = [
  { key: "intake", label: "Intake", statuses: ["new", "gathering", "waiting_on_requester", "triaged"] },
  { key: "work", label: "In progress", statuses: ["investigating", "fixing", "prd_drafting", "prd_review", "reopened"] },
  { key: "waiting", label: "Waiting on people", statuses: ["awaiting_approval", "escalated"] },
  { key: "delivery", label: "Delivery & validation", statuses: ["in_delivery", "validating"] },
  { key: "done", label: "Done", statuses: ["resolved", "closed"] },
];

export const CASE_STATUSES = STATUS_GROUPS.flatMap((g) => g.statuses);
export const CASE_TYPES = ["undetermined", "bug", "feature", "enhancement", "config_ops", "duplicate"];
