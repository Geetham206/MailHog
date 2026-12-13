import { useState } from "react";
import { Link } from "react-router-dom";
import { useApprovals, useCases, useDecideApproval, usePrdDiff } from "../api/hooks";
import type { Approval } from "../api/types";
import { useAuth } from "../lib/auth";
import { canDecide, ROLE_LABEL } from "../lib/rbac";
import { ago, fmtDate, humanize } from "../lib/format";
import { useUserName } from "../lib/users";
import { Badge, Button, Card, cx, Empty, ErrorBox, inputCls, Spinner, StatusBadge } from "../components/ui";
import { JsonBlock } from "../components/Payload";
import { SideBySideDiff } from "../components/DiffView";
import { Markdown } from "../components/Markdown";
import { configChangeView } from "../lib/approvalPayload";

export default function ApprovalsPage() {
  const [tab, setTab] = useState<"pending" | "decided">("pending");
  const q = useApprovals(tab === "pending" ? { status: "pending", mine: true } : { mine: true });
  const cases = useCases({ scope: "all" });
  const caseById = new Map((cases.data ?? []).map((c) => [c.id, c]));
  const rows = (q.data ?? []).filter((a) => (tab === "pending" ? a.status === "pending" : a.status !== "pending"));

  return (
    <div className="mx-auto max-w-5xl">
      <div className="mb-4 flex items-center gap-3">
        <h1 className="mr-auto text-xl font-semibold">Approvals inbox</h1>
        {(["pending", "decided"] as const).map((t) => (
          <button key={t} onClick={() => setTab(t)} className={cx("rounded-md px-3 py-1.5 text-sm capitalize", tab === t ? "bg-indigo-600 text-white" : "hover:bg-slate-100 dark:hover:bg-slate-800")}>{t}</button>
        ))}
      </div>
      {q.isLoading && <Spinner label="Loading…" />}
      <ErrorBox error={q.error} />
      {!q.isLoading && rows.length === 0 && <Empty>{tab === "pending" ? "Nothing waiting for your role. 🎉" : "No decisions yet."}</Empty>}
      <div className="space-y-3">
        {rows.map((a) => <ApprovalCard key={a.id} a={a} caseLabel={caseById.get(a.case_id)?.display_id} caseTitle={caseById.get(a.case_id)?.title} />)}
      </div>
    </div>
  );
}

export function ApprovalCard({ a, caseLabel, caseTitle }: { a: Approval; caseLabel?: string; caseTitle?: string }) {
  const { user } = useAuth();
  const name = useUserName();
  const decide = useDecideApproval();
  const [comment, setComment] = useState("");
  const allowed = a.status === "pending" && canDecide(user?.role, a.required_role);
  const overdue = a.status === "pending" && new Date(a.due_at).getTime() < Date.now();

  return (
    <Card
      title={
        <span className="flex flex-wrap items-center gap-2">
          <Badge tone="violet">{humanize(a.subject_type)}</Badge>
          <Link to={`/cases/${a.case_id}`} className="font-mono text-indigo-600">{caseLabel ?? "case"}</Link>
          <span className="font-normal text-slate-600 dark:text-slate-300">{caseTitle}</span>
        </span>
      }
      actions={
        <span className="flex items-center gap-2 text-xs text-slate-500">
          needs <Badge>{ROLE_LABEL[a.required_role] ?? a.required_role}</Badge>
          <span title={fmtDate(a.created_at)}>requested {ago(a.created_at)}</span>
          {overdue && <Badge tone="red">overdue</Badge>}
          <StatusBadge status={a.status} />
        </span>
      }
    >
      <ApprovalDetail a={a} />
      {a.status !== "pending" && (
        <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">
          {humanize(a.status)} by {name(a.approver_id, "—")} {a.decided_at && `· ${fmtDate(a.decided_at)}`}{a.comment && ` — “${a.comment}”`}
        </p>
      )}
      {allowed && (
        <div className="mt-4 flex flex-wrap items-end gap-2 border-t border-slate-200 pt-3 dark:border-slate-800">
          <label className="min-w-[16rem] flex-1 text-sm">
            <span className="sr-only">Comment</span>
            <input className={inputCls} placeholder="Comment (recorded in the audit trail)" value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
          <Button disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, decision: "approve", comment })}>Approve</Button>
          <Button variant="danger" disabled={decide.isPending || !comment.trim()} title={comment.trim() ? "" : "Say why when rejecting"} onClick={() => decide.mutate({ id: a.id, decision: "reject", comment })}>Reject</Button>
          <div className="w-full"><ErrorBox error={decide.error} /></div>
        </div>
      )}
    </Card>
  );
}

/** Subject-specific detail: config before/after, PRD diff, decision text, PR link. */
function ApprovalDetail({ a }: { a: Approval }) {
  const p = (a.payload ?? {}) as Record<string, unknown>;
  return (
    <div className="space-y-2">
      {typeof p.summary === "string" && <p className="text-sm font-medium">{p.summary}</p>}
      <ApprovalSubjectDetail a={a} p={p} />
    </div>
  );
}

function ApprovalSubjectDetail({ a, p }: { a: Approval; p: Record<string, unknown> }) {
  const str = (k: string) => (p[k] === undefined || p[k] === null ? undefined : String(p[k]));
  switch (a.subject_type) {
    case "config_change":
    case "runbook_action": {
      const v = configChangeView(p);
      return (
        <div className="space-y-2 text-sm">
          {v.runbook && <p className="text-xs text-slate-500">{v.runbook}</p>}
          <div className="flex flex-wrap gap-2 text-xs">
            {v.key && <Badge>key: {v.key}</Badge>}
            {v.scope && <Badge>scope: {v.scope}</Badge>}
            {v.env && <Badge tone="teal">env: {v.env}</Badge>}
            {v.action && <Badge>action: {v.action}</Badge>}
            {v.params.map(([k, val]) => <Badge key={k}>{k}: {val}</Badge>)}
          </div>
          {(v.before !== undefined || v.after !== undefined) && (
            <div className="grid gap-2 sm:grid-cols-2">
              <div><div className="mb-1 text-xs font-semibold text-slate-500">Before</div><JsonBlock value={v.before ?? "—"} /></div>
              <div><div className="mb-1 text-xs font-semibold text-slate-500">After</div><JsonBlock value={v.after ?? "—"} /></div>
            </div>
          )}
          {v.rationale && <Markdown>{v.rationale}</Markdown>}
          <details><summary className="cursor-pointer text-xs text-slate-500">Full payload</summary><JsonBlock value={p} /></details>
        </div>
      );
    }
    case "prd_version": {
      const prdId = str("prd_id");
      const to = Number(p.version ?? p.to_version ?? 0);
      const from = Number(p.diff_from_version ?? 0) || (to > 1 ? to - 1 : 0);
      return <PrdApprovalDiff prdId={prdId} from={from} to={to} payload={p} />;
    }
    case "decision":
    case "conflict_resolution":
      return (
        <div className="space-y-2 text-sm">
          {str("code") && <Badge tone="blue">{str("code")}</Badge>}
          {(str("statement") || str("new_statement")) && (
            <blockquote className="border-l-4 border-indigo-400 bg-indigo-50 px-3 py-2 dark:bg-indigo-950">{str("statement") ?? str("new_statement")}</blockquote>
          )}
          {str("rationale") && <Markdown>{str("rationale")!}</Markdown>}
          <details><summary className="cursor-pointer text-xs text-slate-500">Full payload</summary><JsonBlock value={p} /></details>
        </div>
      );
    case "fix_pr":
      return (
        <div className="space-y-2 text-sm">
          {str("pr_url") && <a href={str("pr_url")} target="_blank" rel="noreferrer" className="text-indigo-600 underline">Pull request #{str("pr_number") ?? str("number")} ↗</a>}
          {str("title") && <div className="font-medium">{str("title")}</div>}
          <details><summary className="cursor-pointer text-xs text-slate-500">Full payload</summary><JsonBlock value={p} /></details>
        </div>
      );
    default:
      return <JsonBlock value={p} />;
  }
}

function PrdApprovalDiff({ prdId, from, to, payload }: { prdId?: string; from: number; to: number; payload: Record<string, unknown> }) {
  const embedded = typeof payload.markdown_diff === "string" ? payload.markdown_diff : null;
  const d = usePrdDiff(prdId, from, to, !embedded && !!prdId && from > 0 && to > 0);
  if (!prdId || !to) return <JsonBlock value={payload} />;
  if (embedded) {
    return (
      <div className="space-y-2">
        <div className="text-sm">PRD <b>v{to}</b> compared with <b>v{from || "—"}</b>{Array.isArray(payload.changed_sections) && <> — changed: {(payload.changed_sections as string[]).map(humanize).join(", ")}</>}</div>
        <SideBySideDiff diff={embedded} leftLabel={`v${from}`} rightLabel={`v${to}`} />
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <div className="text-sm">PRD version <b>v{to}</b>{from ? <> compared with <b>v{from}</b></> : null}{d.data?.changed_sections?.length ? <> — changed: {d.data.changed_sections.map(humanize).join(", ")}</> : null}</div>
      {d.isLoading && <Spinner />}
      <ErrorBox error={d.error} />
      {d.data && <SideBySideDiff diff={d.data.markdown_diff} leftLabel={`v${from}`} rightLabel={`v${to}`} />}
      {!from && <p className="text-xs text-slate-500">First version — nothing to compare with.</p>}
    </div>
  );
}
