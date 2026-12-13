import { useState } from "react";
import {
  useApprovals, useAudit, useAuditVerify, useClassifications, useConfirmResolution, useFeedback, useFollowUps,
  useInvestigation, useOverride, useTickets, useToolCalls, useUnderstanding, useUsage, useValidations,
} from "../../api/hooks";
import type { AuditEvent, Case, Evidence, FixAttempt, Ticket } from "../../api/types";
import { useAuth } from "../../lib/auth";
import { ago, fmtDate, fmtInt, fmtPct, fmtUsd, humanize } from "../../lib/format";
import { useUserName } from "../../lib/users";
import { UnifiedDiff } from "../../components/DiffView";
import { Markdown } from "../../components/Markdown";
import { JsonBlock, Payload } from "../../components/Payload";
import { HBarChart } from "../../components/Charts";
import { ApprovalCard } from "../Approvals";
import { Badge, Button, Card, cx, Empty, ErrorBox, inputCls, Loading, Meter, StatusBadge, TypeBadge } from "../../components/ui";

// ------------------------------------------------------------------ Understanding
const SOURCE_TONE = { user: "blue", tool: "teal", knowledge: "violet", agent_inference: "amber" } as const;

export function UnderstandingTab({ caseId }: { caseId: string }) {
  const q = useUnderstanding(caseId);
  const name = useUserName();
  return (
    <Loading q={q}>
      {(u) => {
        const facts = u.facts.filter((f) => !f.superseded_by_id);
        const superseded = u.facts.length - facts.length;
        return (
          <div className="space-y-5">
            <Meter value={u.sufficiency_score} label="Information sufficiency (agent's own estimate)" />
            <section>
              <h3 className="mb-2 text-sm font-semibold">Facts <span className="font-normal text-slate-500">({facts.length}{superseded ? `, ${superseded} superseded` : ""})</span></h3>
              {facts.length === 0 ? <Empty>No facts recorded yet.</Empty> : (
                <ul className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
                  {facts.map((f) => (
                    <li key={f.id} className="flex flex-wrap items-baseline gap-2 py-1.5">
                      <span className="font-mono text-xs text-slate-500">{f.key}</span>
                      <span className="flex-1">{f.value}</span>
                      <Badge tone={SOURCE_TONE[f.source as keyof typeof SOURCE_TONE] ?? "slate"} title={f.evidence_id ? `evidence ${f.evidence_id}` : undefined}>{humanize(f.source)}</Badge>
                      {f.confidence < 1 && <span className="text-xs text-slate-500">{fmtPct(f.confidence)}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section>
              <h3 className="mb-2 text-sm font-semibold">Open questions</h3>
              {u.open_questions.length === 0 ? <Empty>No questions.</Empty> : (
                <ul className="space-y-2 text-sm">
                  {u.open_questions.map((qq) => (
                    <li key={qq.id} className="rounded border border-slate-200 p-2 dark:border-slate-800">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="flex-1 font-medium">{qq.question}</span>
                        {qq.blocking && <Badge tone="red">blocking</Badge>}
                        <StatusBadge status={qq.status} />
                      </div>
                      {qq.why && <p className="mt-1 text-xs text-slate-500">Why: {qq.why}</p>}
                      <p className="mt-0.5 text-xs text-slate-500">Asked to {qq.asked_to_user_id ? name(qq.asked_to_user_id) : "— (not asked yet)"} · {ago(qq.created_at)}</p>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section>
              <h3 className="mb-2 text-sm font-semibold">Assumptions</h3>
              {u.assumptions.length === 0 ? <Empty>No assumptions recorded.</Empty> : (
                <ul className="space-y-1 text-sm">
                  {u.assumptions.map((a) => (
                    <li key={a.id} className="flex items-start gap-2">
                      <StatusBadge status={a.status} />
                      <span className={cx(a.status === "rejected" && "line-through opacity-70")}>{a.statement}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        );
      }}
    </Loading>
  );
}

// ------------------------------------------------------------------ Classification
const LABELS = ["bug", "feature", "enhancement", "config_ops", "duplicate"];

export function ClassificationTab({ caseId }: { caseId: string }) {
  const q = useClassifications(caseId);
  const { can } = useAuth();
  const name = useUserName();
  const override = useOverride(caseId);
  const feedback = useFeedback();
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState("bug");
  const [reason, setReason] = useState("");

  return (
    <div className="space-y-4">
      {can("classification.override") && (
        <div>
          {!open ? <Button variant="secondary" onClick={() => setOpen(true)}>Override classification</Button> : (
            <form className="space-y-2 rounded-md border border-slate-200 p-3 dark:border-slate-800" onSubmit={(e) => {
              e.preventDefault();
              override.mutate({ label, reason }, { onSuccess: () => { setOpen(false); setReason(""); } });
            }}>
              <div className="flex flex-wrap gap-2">
                <select aria-label="New label" className={cx(inputCls, "w-48")} value={label} onChange={(e) => setLabel(e.target.value)}>
                  {LABELS.map((l) => <option key={l} value={l}>{humanize(l)}</option>)}
                </select>
                <input aria-label="Reason" className={cx(inputCls, "flex-1")} placeholder="Reason (stored as feedback and reused as a lesson)" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} />
              </div>
              <div className="flex gap-2">
                <Button type="submit" disabled={override.isPending || reason.trim().length < 3}>Save override</Button>
                <Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
              </div>
              <ErrorBox error={override.error} />
            </form>
          )}
        </div>
      )}
      <Loading q={q}>
        {(rows) => rows.length === 0 ? <Empty>Not classified yet.</Empty> : (
          <ol className="space-y-3">
            {[...rows].sort((a, b) => b.version - a.version).map((c, i) => (
              <li key={c.id} className={cx("rounded-lg border p-3", i === 0 ? "border-indigo-300 dark:border-indigo-800" : "border-slate-200 opacity-80 dark:border-slate-800")}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-slate-500">v{c.version}</span>
                  <TypeBadge type={c.label} confidence={c.confidence} />
                  {i === 0 && <Badge tone="green">current</Badge>}
                  <span className="ml-auto text-xs text-slate-500">
                    by {c.created_by === "agent" ? "agent" : name(c.created_by_user_id, "user")} · {fmtDate(c.created_at)}
                  </span>
                </div>
                <div className="mt-2"><Markdown>{c.rationale}</Markdown></div>
                {c.alternatives?.length > 0 && (
                  <div className="mt-2">
                    <div className="text-xs font-semibold text-slate-500">Alternatives considered</div>
                    <ul className="mt-1 space-y-1 text-sm">
                      {c.alternatives.map((a, j) => (
                        <li key={j} className="flex flex-wrap items-baseline gap-2">
                          <TypeBadge type={String(a.label)} confidence={typeof a.confidence === "number" ? a.confidence : null} />
                          {a.would_flip_if ? <span className="text-slate-600 dark:text-slate-300">would flip if: {String(a.would_flip_if)}</span> : null}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {i === 0 && c.created_by === "agent" && can("feedback.give") && (
                  <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
                    Was this right?
                    <button className="rounded px-1 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Thumbs up" onClick={() => feedback.mutate({ case_id: caseId, target_type: "classification", target_id: c.id, verdict: "up" })}>👍</button>
                    <button className="rounded px-1 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Thumbs down" onClick={() => feedback.mutate({ case_id: caseId, target_type: "classification", target_id: c.id, verdict: "down" })}>👎</button>
                    {feedback.isSuccess && <span className="text-emerald-600">Thanks — recorded.</span>}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
      </Loading>
    </div>
  );
}

// ------------------------------------------------------------------ Investigation
function EvidenceItem({ e }: { e: Evidence }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="rounded border border-slate-200 dark:border-slate-800">
      <button className="flex w-full items-start gap-2 p-2 text-left text-sm" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Badge tone="teal">{e.kind}</Badge>
        <span className="flex-1">{e.summary}</span>
        <span className="text-xs text-slate-400">{open ? "▾" : "▸"}</span>
      </button>
      {open && <div className="border-t border-slate-200 p-2 dark:border-slate-800"><Payload value={e.payload} kind={e.kind} /></div>}
    </li>
  );
}

function AttemptCard({ a }: { a: FixAttempt }) {
  const [tab, setTab] = useState<"diff" | "tests">("diff");
  return (
    <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-semibold">Attempt {a.attempt_no}</span>
        <StatusBadge status={a.result} />
        <span className="font-mono text-xs text-slate-500">{a.branch}</span>
        {a.pr_url && <a href={a.pr_url} target="_blank" rel="noreferrer" className="ml-auto text-xs text-indigo-600 underline">Pull request ↗</a>}
      </div>
      {a.refuted_assumption && <p className="mt-2 rounded bg-amber-50 px-2 py-1 text-sm dark:bg-amber-950"><b>Refuted assumption:</b> {a.refuted_assumption}</p>}
      {a.failure_analysis && <div className="mt-2 text-sm"><b>Failure analysis</b><Markdown>{a.failure_analysis}</Markdown></div>}
      <div className="mt-2 flex gap-2 text-xs">
        {(["diff", "tests"] as const).map((t) => <button key={t} onClick={() => setTab(t)} className={cx("rounded px-2 py-0.5", tab === t ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "bg-slate-100 dark:bg-slate-800")}>{t === "diff" ? "Diff" : "Test results"}</button>)}
      </div>
      <div className="mt-2">
        {tab === "diff" ? <UnifiedDiff diff={a.diff ?? ""} /> : (
          <>
            {a.test_command && <div className="mb-1 font-mono text-xs text-slate-500">$ {a.test_command}</div>}
            <pre className="max-h-80 overflow-auto rounded bg-slate-950 p-2 text-xs text-slate-100">{a.test_output || "(no output)"}</pre>
          </>
        )}
      </div>
    </div>
  );
}

export function InvestigationTab({ caseId }: { caseId: string }) {
  const q = useInvestigation(caseId);
  return (
    <Loading q={q}>
      {(inv) => (
        <div className="space-y-5">
          {inv.hypotheses.length + inv.evidence.length + inv.fix_attempts.length + inv.escalations.length === 0 && <Empty>No investigation yet.</Empty>}
          {inv.hypotheses.length > 0 && (
            <section>
              <h3 className="mb-2 text-sm font-semibold">Hypotheses</h3>
              <ul className="space-y-1.5 text-sm">
                {inv.hypotheses.map((h) => (
                  <li key={h.id} className="flex items-start gap-2">
                    <StatusBadge status={h.status} />
                    <span className={cx("flex-1", h.status === "refuted" && "line-through opacity-70")}>{h.statement}</span>
                    <span className="text-xs text-slate-500">{fmtPct(h.confidence)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {inv.evidence.length > 0 && (
            <section>
              <h3 className="mb-2 text-sm font-semibold">Evidence ({inv.evidence.length})</h3>
              <ul className="space-y-1.5">{inv.evidence.map((e) => <EvidenceItem key={e.id} e={e} />)}</ul>
            </section>
          )}
          {inv.fix_attempts.length > 0 && (
            <section className="space-y-3">
              <h3 className="text-sm font-semibold">Fix attempts</h3>
              {[...inv.fix_attempts].sort((a, b) => a.attempt_no - b.attempt_no).map((a) => <AttemptCard key={a.id} a={a} />)}
            </section>
          )}
          {inv.escalations.map((esc) => (
            <Card key={esc.id} title={<span className="flex items-center gap-2">Escalation report → {humanize(esc.to_role)} <StatusBadge status={esc.status} /></span>}>
              <Markdown>{esc.report_markdown || "_(empty report)_"}</Markdown>
            </Card>
          ))}
        </div>
      )}
    </Loading>
  );
}

// ------------------------------------------------------------------ Tickets
export function TicketsTab({ caseId }: { caseId: string }) {
  const q = useTickets({ case_id: caseId });
  const name = useUserName();
  return (
    <Loading q={q}>
      {(tickets) => {
        if (!tickets.length) return <Empty>No tickets for this case.</Empty>;
        const children = (pid: string | null) => tickets.filter((t) => t.parent_id === pid);
        const roots = tickets.filter((t) => !t.parent_id || !tickets.some((x) => x.id === t.parent_id));
        const Node = ({ t, depth }: { t: Ticket; depth: number }) => {
          const blockedBy = (t.links ?? []).filter((l) => (l.kind === "blocks" && l.direction === "in"));
          const deps = (t.links ?? []).filter((l) => l.kind === "depends_on" && l.direction === "out");
          return (
            <li>
              <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 py-1.5 text-sm dark:border-slate-800" style={{ paddingLeft: depth * 20 }}>
                <span className="font-mono text-xs text-slate-500">{t.key}</span>
                <Badge tone={t.kind === "epic" ? "violet" : t.kind === "story" ? "blue" : "slate"}>{t.kind}</Badge>
                <span className="flex-1">{t.title}</span>
                {blockedBy.length > 0 && <Badge tone="red">blocked by {blockedBy.map((b) => b.ticket).join(", ")}</Badge>}
                {deps.length > 0 && <Badge>depends on {deps.map((b) => b.ticket).join(", ")}</Badge>}
                {t.prd_section && <span className="text-xs text-slate-500">§ {humanize(t.prd_section)}</span>}
                <span className="text-xs text-slate-500">{t.assignee_id ? name(t.assignee_id) : "unassigned"}</span>
                <StatusBadge status={t.status} />
              </div>
              {children(t.id).length > 0 && <ul>{children(t.id).map((c) => <Node key={c.id} t={c} depth={depth + 1} />)}</ul>}
            </li>
          );
        };
        return <ul>{roots.map((t) => <Node key={t.id} t={t} depth={0} />)}</ul>;
      }}
    </Loading>
  );
}

// ------------------------------------------------------------------ Validation & follow-ups
export function ValidationTab({ caseObj }: { caseObj: Case }) {
  const { user } = useAuth();
  const v = useValidations(caseObj.id);
  const f = useFollowUps(caseObj.id);
  const approvals = useApprovals({ case_id: caseObj.id });
  const confirm = useConfirmResolution(caseObj.id);
  const [comment, setComment] = useState("");
  const canConfirm = (user?.id === caseObj.requester_id || user?.role === "admin") && ["validating", "resolved", "in_delivery"].includes(caseObj.status);

  return (
    <div className="space-y-5">
      {canConfirm && (
        <Card title="Did this solve your problem?">
          <div className="flex flex-wrap gap-2">
            <input className={cx(inputCls, "flex-1")} placeholder="Optional comment" value={comment} onChange={(e) => setComment(e.target.value)} aria-label="Comment" />
            <Button onClick={() => confirm.mutate({ resolved: true, comment })} disabled={confirm.isPending}>Yes, it's fixed</Button>
            <Button variant="danger" onClick={() => confirm.mutate({ resolved: false, comment })} disabled={confirm.isPending}>No — reopen</Button>
          </div>
          <div className="mt-2"><ErrorBox error={confirm.error} /></div>
          {confirm.isSuccess && <p className="mt-2 text-sm text-emerald-600">Thanks — recorded.</p>}
        </Card>
      )}
      <section>
        <h3 className="mb-2 text-sm font-semibold">Validations</h3>
        <Loading q={v}>
          {(rows) => rows.length === 0 ? <Empty>No validation runs yet.</Empty> : (
            <ul className="space-y-2">
              {rows.map((r) => (
                <li key={r.id} className="rounded border border-slate-200 p-2 text-sm dark:border-slate-800">
                  <div className="flex items-center gap-2"><Badge>{humanize(r.kind)}</Badge><StatusBadge status={r.result} /><span className="ml-auto text-xs text-slate-500">{fmtDate(r.created_at)}</span></div>
                  <details className="mt-1"><summary className="cursor-pointer text-xs text-slate-500">Details</summary><JsonBlock value={r.details} /></details>
                </li>
              ))}
            </ul>
          )}
        </Loading>
      </section>
      <section>
        <h3 className="mb-2 text-sm font-semibold">Follow-ups</h3>
        <Loading q={f}>
          {(rows) => rows.length === 0 ? <Empty>No follow-ups scheduled.</Empty> : (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="py-1">Kind</th><th>Who</th><th>Reason</th><th>Next</th><th>Tries</th><th>Status</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="border-t border-slate-100 align-top dark:border-slate-800">
                    <td className="py-1.5 pr-2">{humanize(r.kind)}</td>
                    <td className="pr-2">{r.target}</td>
                    <td className="pr-2 text-slate-600 dark:text-slate-300">{r.reason}</td>
                    <td className="pr-2 text-xs">{fmtDate(r.next_run_at)}</td>
                    <td className="pr-2">{r.attempts}</td>
                    <td><StatusBadge status={r.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Loading>
      </section>
      <section>
        <h3 className="mb-2 text-sm font-semibold">Approvals on this case</h3>
        <Loading q={approvals}>
          {(rows) => rows.length === 0 ? <Empty>No approvals requested.</Empty> : (
            <div className="space-y-2">{rows.map((a) => <ApprovalCard key={a.id} a={a} caseLabel={caseObj.display_id} />)}</div>
          )}
        </Loading>
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ Timeline
const ACTION_TONE = (action: string) =>
  action.startsWith("approval") ? "amber" : action.startsWith("tool.denied") ? "red" : action.startsWith("tool") ? "teal"
    : action.startsWith("case") ? "blue" : action.startsWith("classification") ? "violet" : action.startsWith("decision") || action.startsWith("conflict") ? "red" : "slate";

export function TimelineTab({ caseId }: { caseId: string }) {
  const { can } = useAuth();
  const q = useAudit(caseId);
  const verify = useAuditVerify(can("audit.verify"));
  const name = useUserName();
  const [filter, setFilter] = useState("");
  const [hideTools, setHideTools] = useState(false);

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <input className={cx(inputCls, "max-w-xs")} placeholder="Filter actions…" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter actions" />
        <label className="flex items-center gap-1 text-sm"><input type="checkbox" checked={hideTools} onChange={(e) => setHideTools(e.target.checked)} /> hide tool calls</label>
        {can("audit.verify") && (
          <span className="ml-auto">
            {verify.data ? (
              verify.data.ok
                ? <Badge tone="green" title={`${verify.data.count} events, hash chain intact`}>integrity verified ✓</Badge>
                : <Badge tone="red" title={`first bad event #${verify.data.first_bad_id}`}>integrity check FAILED</Badge>
            ) : verify.error ? <Badge tone="red">verify failed</Badge> : <Badge>verifying…</Badge>}
          </span>
        )}
      </div>
      <Loading q={q}>
        {(rows) => {
          const shown = rows.filter((r) => (!filter || r.action.includes(filter)) && (!hideTools || !r.action.startsWith("tool.")));
          return shown.length === 0 ? <Empty>No events.</Empty> : (
            <ol className="relative space-y-1 border-l border-slate-200 pl-4 dark:border-slate-800">
              {[...shown].sort((a, b) => a.id - b.id).map((e) => <TimelineRow key={e.id} e={e} actor={e.actor_type === "user" ? name(e.actor_id, "user") : e.actor_type} />)}
            </ol>
          );
        }}
      </Loading>
    </div>
  );
}

function TimelineRow({ e, actor }: { e: AuditEvent; actor: string }) {
  const [open, setOpen] = useState(false);
  const p = (e.payload ?? {}) as Record<string, unknown>;
  const hint = typeof p.reason === "string" ? p.reason : typeof p.tool === "string" ? p.tool : typeof p.to === "string" ? `→ ${p.to}` : "";
  return (
    <li className="relative">
      <span className="absolute -left-[21px] top-2 h-2.5 w-2.5 rounded-full border-2 border-white bg-slate-400 dark:border-slate-900" />
      <button className="flex w-full flex-wrap items-center gap-2 py-1 text-left text-sm" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="w-32 shrink-0 text-xs text-slate-500">{fmtDate(e.ts)}</span>
        <Badge tone={ACTION_TONE(e.action)}>{e.action}</Badge>
        <span className="text-xs text-slate-600 dark:text-slate-300">{actor}</span>
        <span className="flex-1 truncate text-xs text-slate-500">{hint}</span>
      </button>
      {open && (
        <div className="mb-2 ml-32">
          <JsonBlock value={e.payload} />
          <div className="mt-1 font-mono text-[0.65rem] text-slate-400">#{e.id} hash {e.hash.slice(0, 16)}… prev {e.prev_hash.slice(0, 16)}…</div>
        </div>
      )}
    </li>
  );
}

// ------------------------------------------------------------------ Cost
export function CostTab({ caseId }: { caseId: string }) {
  const q = useUsage(caseId);
  const tc = useToolCalls(caseId);
  return (
    <Loading q={q}>
      {(u) => {
        const budgetPct = u.budget_usd ? Number(u.cost_usd) / u.budget_usd : 0;
        const cacheHit = u.cache_read_tokens + u.input_tokens ? u.cache_read_tokens / (u.cache_read_tokens + u.input_tokens) : null;
        return (
          <div className="space-y-5">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              {[
                ["Cost", fmtUsd(u.cost_usd, 4)],
                ["LLM calls", `${u.llm_calls}${u.llm_errors ? ` (${u.llm_errors} errors)` : ""}`],
                ["Tokens", fmtInt(u.tokens_used)],
                ["Cache-hit ratio", fmtPct(cacheHit)],
              ].map(([k, v]) => (
                <div key={k} className="rounded border border-slate-200 p-2 dark:border-slate-800"><div className="text-xs text-slate-500">{k}</div><div className="text-lg font-semibold tabular-nums">{v}</div></div>
              ))}
            </div>
            <Meter value={budgetPct} label={`Budget used (of ${fmtUsd(u.budget_usd)})`} />
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500">
                <tr><th className="py-1">Purpose</th><th className="text-right">Calls</th><th className="text-right">Input</th><th className="text-right">Output</th><th className="text-right">Cache read</th><th className="text-right">p50 ms</th><th className="text-right">p95 ms</th><th className="text-right">Cost</th></tr>
              </thead>
              <tbody>
                {u.by_purpose.map((b) => (
                  <tr key={b.purpose} className="border-t border-slate-100 tabular-nums dark:border-slate-800">
                    <td className="py-1">{b.purpose}</td><td className="text-right">{b.calls}</td><td className="text-right">{fmtInt(b.input_tokens)}</td>
                    <td className="text-right">{fmtInt(b.output_tokens)}</td><td className="text-right">{fmtInt(b.cache_read_tokens)}</td>
                    <td className="text-right">{b.p50_latency_ms != null ? Math.round(b.p50_latency_ms) : "—"}</td>
                    <td className="text-right">{b.p95_latency_ms != null ? Math.round(b.p95_latency_ms) : "—"}</td>
                    <td className="text-right">{fmtUsd(b.cost_usd, 4)}</td>
                  </tr>
                ))}
                {u.by_purpose.length === 0 && <tr><td colSpan={8}><Empty>No LLM calls yet.</Empty></td></tr>}
              </tbody>
            </table>
            {u.by_purpose.length > 0 && (
              <HBarChart title="Cost by purpose" data={u.by_purpose.map((b) => ({ label: b.purpose, value: Number(b.cost_usd), display: fmtUsd(b.cost_usd, 4) }))} />
            )}
            <section>
              <h3 className="mb-2 text-sm font-semibold">Tool calls ({u.tool_calls}) {Object.entries(u.tool_calls_by_status).map(([k, v]) => <span key={k} className="ml-1"><StatusBadge status={k} /> {v}</span>)}</h3>
              <Loading q={tc}>
                {(rows) => (
                  <ul className="max-h-96 overflow-auto text-xs">
                    {rows.map((r) => (
                      <li key={r.id} className="flex items-center gap-2 border-t border-slate-100 py-1 dark:border-slate-800">
                        <span className="w-28 text-slate-500">{fmtDate(r.created_at)}</span>
                        <span className="w-44 truncate font-mono">{r.tool_name}</span>
                        <StatusBadge status={r.status} />
                        <span className="flex-1 truncate text-slate-600 dark:text-slate-300" title={r.output_summary ?? undefined}>{r.output_summary}</span>
                        <span className="w-16 text-right tabular-nums text-slate-500">{r.latency_ms} ms</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Loading>
            </section>
          </div>
        );
      }}
    </Loading>
  );
}
