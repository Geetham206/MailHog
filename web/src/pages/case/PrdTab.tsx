import { useEffect, useState } from "react";
import { ApiError } from "../../api/client";
import {
  useAddPrdComment, usePatchPrdSection, usePrd, usePrdComments, usePrdDiff, usePrdVersion, usePrdVersions, useResolveConflict,
} from "../../api/hooks";
import type { Conflict, Decision, Prd } from "../../api/types";
import { useAuth } from "../../lib/auth";
import { fmtDate, humanize } from "../../lib/format";
import { useUserName } from "../../lib/users";
import { SideBySideDiff } from "../../components/DiffView";
import { Markdown } from "../../components/Markdown";
import { JsonBlock } from "../../components/Payload";
import { Badge, Button, Card, cx, Empty, ErrorBox, inputCls, Loading, StatusBadge } from "../../components/ui";

// CONTRACTS §9.2 section keys.
const SECTIONS = [
  "problem", "goals", "non_goals", "personas", "current_state", "proposed_solution", "alternatives", "user_stories",
  "functional_requirements", "non_functional_requirements", "edge_cases", "open_questions", "dependencies", "risks",
  "acceptance_criteria", "success_metrics", "rollout", "assumptions",
];

export function PrdTab({ caseId }: { caseId: string }) {
  const q = usePrd(caseId);
  return (
    <Loading q={q}>
      {(prd) => (prd ? <PrdView prd={prd} caseId={caseId} /> : <Empty>This case has no PRD. The agent drafts one for feature and enhancement requests.</Empty>)}
    </Loading>
  );
}

function PrdView({ prd, caseId }: { prd: Prd; caseId: string }) {
  const { can } = useAuth();
  const [mode, setMode] = useState<"read" | "diff" | "edit">("read");
  const [version, setVersion] = useState(prd.current_version);
  const versions = usePrdVersions(prd.id);
  const v = usePrdVersion(prd.id, version);
  const openConflicts = prd.conflicts.filter((c) => c.status === "open");
  useEffect(() => setVersion(prd.current_version), [prd.current_version]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-base font-semibold">{prd.title}</h2>
        <StatusBadge status={prd.status} />
        {prd.approved_version && <Badge tone="green">approved v{prd.approved_version}</Badge>}
        <select aria-label="Version" className={cx(inputCls, "w-40")} value={version} onChange={(e) => setVersion(Number(e.target.value))}>
          {(versions.data ?? []).slice().reverse().map((x) => (
            <option key={x.version} value={x.version}>v{x.version}{x.version === prd.current_version ? " (current)" : ""}{x.version === prd.approved_version ? " ✓" : ""}</option>
          ))}
        </select>
        {(["read", "diff", ...(can("prd.edit") ? ["edit"] : [])] as const).map((m) => (
          <button key={m} onClick={() => setMode(m as typeof mode)} className={cx("rounded-md px-2.5 py-1 text-sm capitalize", mode === m ? "bg-indigo-600 text-white" : "bg-slate-100 dark:bg-slate-800")}>{m === "diff" ? "Compare" : m}</button>
        ))}
      </div>

      {openConflicts.length > 0 && (
        <div role="alert" className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-100">
          ⚠ {openConflicts.length} open conflict{openConflicts.length > 1 ? "s" : ""} on agreed decision{openConflicts.length > 1 ? "s" : ""} {openConflicts.map((c) => c.decision_code).join(", ")}. The PRD was <b>not</b> edited; dependent tickets are blocked until it is resolved.
        </div>
      )}

      {mode === "read" && (
        <Loading q={v}>
          {(ver) => (
            <div>
              <p className="mb-2 text-xs text-slate-500">v{ver.version} · {ver.author_type} · {fmtDate(ver.created_at)}{ver.change_reason ? ` — ${ver.change_reason}` : ""}</p>
              <div className="rounded-md border border-slate-200 p-4 dark:border-slate-800"><Markdown>{ver.markdown ?? ""}</Markdown></div>
            </div>
          )}
        </Loading>
      )}
      {mode === "diff" && <PrdCompare prd={prd} />}
      {mode === "edit" && <SectionEditor prd={prd} caseId={caseId} />}

      <DecisionsTable decisions={prd.decisions} />
      <ConflictsPanel prd={prd} caseId={caseId} />
      <CommentsPanel prd={prd} />
    </div>
  );
}

function PrdCompare({ prd }: { prd: Prd }) {
  const [a, setA] = useState(prd.approved_version && prd.approved_version !== prd.current_version ? prd.approved_version : Math.max(1, prd.current_version - 1));
  const [b, setB] = useState(prd.current_version);
  const d = usePrdDiff(prd.id, a, b);
  const opts = Array.from({ length: prd.current_version }, (_, i) => i + 1);
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-sm">
        Compare
        <select aria-label="From version" className={cx(inputCls, "w-24")} value={a} onChange={(e) => setA(Number(e.target.value))}>{opts.map((o) => <option key={o} value={o}>v{o}</option>)}</select>
        with
        <select aria-label="To version" className={cx(inputCls, "w-24")} value={b} onChange={(e) => setB(Number(e.target.value))}>{opts.map((o) => <option key={o} value={o}>v{o}</option>)}</select>
        {d.data && <span className="text-xs text-slate-500">changed: {d.data.changed_sections.map(humanize).join(", ") || "nothing"}</span>}
      </div>
      {a === b ? <p className="text-sm text-slate-500">Pick two different versions.</p> : (
        <Loading q={d}>{(diff) => <SideBySideDiff diff={diff.markdown_diff} leftLabel={`v${a}`} rightLabel={`v${b}`} />}</Loading>
      )}
    </div>
  );
}

function SectionEditor({ prd, caseId }: { prd: Prd; caseId: string }) {
  const content = (prd.version?.content ?? {}) as Record<string, unknown>;
  const [section, setSection] = useState("problem");
  const current = content[section];
  const isText = typeof current === "string" || current === undefined;
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [parseErr, setParseErr] = useState<string | null>(null);
  const patch = usePatchPrdSection(caseId);
  const locked = Array.isArray(prd.locked_sections) ? prd.locked_sections : Object.keys(prd.locked_sections ?? {});

  useEffect(() => {
    const cur = content[section];
    setValue(typeof cur === "string" ? cur : JSON.stringify(cur ?? [], null, 2));
    setParseErr(null);
    patch.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, prd.current_version]);

  const submit = () => {
    let parsed: unknown = value;
    if (!isText) {
      try { parsed = JSON.parse(value); } catch (e) { setParseErr(`Invalid JSON: ${(e as Error).message}`); return; }
    }
    setParseErr(null);
    patch.mutate({ prdId: prd.id, section, value: parsed, change_reason: reason || `PM edit of ${section}` });
  };

  const err = patch.error instanceof ApiError ? patch.error : null;
  const body = (err?.body ?? {}) as { detail?: string; decision_codes?: string[]; conflicts?: unknown[]; locked?: unknown };

  return (
    <Card title="Edit a section (creates a new version)">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Section" className={cx(inputCls, "w-64")} value={section} onChange={(e) => setSection(e.target.value)}>
            {SECTIONS.map((s) => <option key={s} value={s}>{humanize(s)}{locked.some((l) => String(l).startsWith(s)) ? " 🔒" : ""}</option>)}
          </select>
          {locked.some((l) => String(l).startsWith(section)) && <Badge tone="amber">contains agreed/contested decisions — locked parts cannot change</Badge>}
        </div>
        <textarea aria-label="Section value" className={cx(inputCls, "h-56 font-mono text-xs")} value={value} onChange={(e) => setValue(e.target.value)} />
        <input aria-label="Change reason" className={inputCls} placeholder="Change reason (shown in the version history)" value={reason} onChange={(e) => setReason(e.target.value)} />
        <Button onClick={submit} disabled={patch.isPending}>Save as new version</Button>
        {parseErr && <ErrorBox error={new Error(parseErr)} />}
        {err?.status === 409 ? (
          <div role="alert" className="rounded-md border border-amber-400 bg-amber-50 p-3 text-sm dark:bg-amber-950">
            <div className="font-semibold">Edit refused: {body.detail}</div>
            {body.decision_codes?.length ? <div className="mt-1">Decision(s) involved: {body.decision_codes.map((c) => <Badge key={c} tone="red">{c}</Badge>)}</div> : null}
            {body.conflicts?.length ? <div className="mt-1">A conflict was raised instead — see the conflicts panel below.</div> : null}
            {body.locked ? <details className="mt-1"><summary className="cursor-pointer text-xs">Locked content</summary><JsonBlock value={body.locked} /></details> : null}
            <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">Agreed decisions can only change through a conflict resolution / approved change, never by direct edit.</p>
          </div>
        ) : <ErrorBox error={patch.error} />}
        {patch.isSuccess && <p className="text-sm text-emerald-600">Saved as a new version.</p>}
      </div>
    </Card>
  );
}

function DecisionsTable({ decisions }: { decisions: Decision[] }) {
  return (
    <Card title={`Decision log (${decisions.length})`}>
      {decisions.length === 0 ? <Empty>No decisions yet.</Empty> : (
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="py-1">Code</th><th>Statement</th><th>Status</th><th>Agreed by</th></tr></thead>
          <tbody>
            {decisions.map((d) => (
              <tr key={d.id} id={`decision-${d.code}`} className={cx("border-t border-slate-100 align-top dark:border-slate-800", d.status === "superseded" && "opacity-70")}>
                <td className="py-1.5 pr-2 font-mono text-xs">{d.code}{d.section && <div className="text-slate-500">§ {humanize(d.section)}</div>}</td>
                <td className="pr-2">
                  <span className={cx(d.status === "superseded" && "line-through")}>{d.statement}</span>
                  {d.superseded_by && <div className="text-xs">superseded by <a href={`#decision-${d.superseded_by}`} className="text-indigo-600">{d.superseded_by}</a></div>}
                  {d.supersedes && <div className="text-xs">supersedes <a href={`#decision-${d.supersedes}`} className="text-indigo-600">{d.supersedes}</a></div>}
                </td>
                <td className="pr-2"><StatusBadge status={d.status} /></td>
                <td className="text-xs text-slate-600 dark:text-slate-300">{d.agreed_by_names.filter(Boolean).join(", ") || "—"}{d.agreed_at && <div className="text-slate-500">{fmtDate(d.agreed_at)}</div>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function ConflictsPanel({ prd, caseId }: { prd: Prd; caseId: string }) {
  if (!prd.conflicts.length) return null;
  return (
    <Card title="Conflicts">
      <div className="space-y-3">{prd.conflicts.map((c) => <ConflictCard key={c.id} c={c} caseId={caseId} />)}</div>
    </Card>
  );
}

function ConflictCard({ c, caseId }: { c: Conflict; caseId: string }) {
  const { can } = useAuth();
  const name = useUserName();
  const resolve = useResolveConflict(caseId);
  const [option, setOption] = useState(c.options.find((o) => o.recommended)?.key ?? c.options[0]?.key ?? "");
  const [rationale, setRationale] = useState("");
  return (
    <div className="rounded-md border border-slate-200 p-3 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-semibold">{c.label}</span> on <Badge tone="red">{c.decision_code}</Badge>
        <StatusBadge status={c.status} />
        <span className="ml-auto text-xs text-slate-500">raised by {c.raised_by ?? name(c.raised_by_user_id)} · {fmtDate(c.created_at)}</span>
      </div>
      <blockquote className="mt-2 border-l-4 border-rose-400 bg-rose-50 px-3 py-1 text-sm dark:bg-rose-950">“{c.conflicting_statement}”</blockquote>
      {c.parties.length > 0 && <p className="mt-1 text-xs text-slate-500">Parties: {c.parties.map((p) => name(p)).join(", ")}</p>}
      {c.evidence.length > 0 && <details className="mt-1"><summary className="cursor-pointer text-xs text-slate-500">Evidence ({c.evidence.length})</summary><JsonBlock value={c.evidence} /></details>}
      {c.options.length > 0 && (
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          {c.options.map((o) => (
            <label key={o.key} className={cx("block cursor-pointer rounded border p-2 text-sm", option === o.key ? "border-indigo-500 ring-1 ring-indigo-500" : "border-slate-200 dark:border-slate-700")}>
              <div className="flex items-center gap-2">
                {c.status === "open" && can("conflict.resolve") && <input type="radio" name={`opt-${c.id}`} checked={option === o.key} onChange={() => setOption(o.key)} />}
                <span className="font-medium">({o.key}) {o.title}</span>
                {o.recommended && <Badge tone="green">recommended</Badge>}
              </div>
              <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{o.description}</p>
              {!!o.pros?.length && <p className="mt-1 text-xs"><b>Pros:</b> {o.pros.join("; ")}</p>}
              {!!o.cons?.length && <p className="text-xs"><b>Cons:</b> {o.cons.join("; ")}</p>}
              {o.compliance_impact && <p className="text-xs"><b>Compliance:</b> {o.compliance_impact}</p>}
            </label>
          ))}
        </div>
      )}
      {c.recommendation_rationale && <p className="mt-2 text-xs text-slate-600 dark:text-slate-300"><b>Why recommended:</b> {c.recommendation_rationale}</p>}
      {c.status === "resolved" && (
        <p className="mt-2 text-sm">Resolved{c.resolution_decision_code ? <> → new decision <a href={`#decision-${c.resolution_decision_code}`} className="text-indigo-600">{c.resolution_decision_code}</a></> : null}: {c.resolution}</p>
      )}
      {c.status === "open" && can("conflict.resolve") && c.options.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          <input aria-label="Rationale" className={cx(inputCls, "flex-1")} placeholder="Rationale (recorded with the resolution)" value={rationale} onChange={(e) => setRationale(e.target.value)} />
          <Button disabled={!option || !rationale.trim() || resolve.isPending} onClick={() => resolve.mutate({ id: c.id, option, rationale })}>Resolve with ({option})</Button>
          <div className="w-full"><ErrorBox error={resolve.error} /></div>
        </div>
      )}
    </div>
  );
}

function CommentsPanel({ prd }: { prd: Prd }) {
  const q = usePrdComments(prd.id);
  const add = useAddPrdComment();
  const name = useUserName();
  const [section, setSection] = useState("problem");
  const [body, setBody] = useState("");
  const rows = q.data ?? [];
  return (
    <Card title={`Section comments (${rows.length})`}>
      <ul className="mb-3 space-y-2 text-sm">
        {rows.map((c) => (
          <li key={c.id} className="rounded bg-slate-50 p-2 dark:bg-slate-800">
            <div className="text-xs text-slate-500"><Badge>{humanize(c.section)}</Badge> v{c.version} · {name(c.user_id)} · {fmtDate(c.created_at)}</div>
            <p className="mt-1 whitespace-pre-wrap">{c.body}</p>
          </li>
        ))}
      </ul>
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); add.mutate({ prdId: prd.id, section, body, version: prd.current_version }, { onSuccess: () => setBody("") }); }}>
        <select aria-label="Comment section" className={cx(inputCls, "w-56")} value={section} onChange={(e) => setSection(e.target.value)}>
          {SECTIONS.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
        <input aria-label="Comment" className={cx(inputCls, "flex-1")} placeholder="Comment on this section…" value={body} onChange={(e) => setBody(e.target.value)} />
        <Button type="submit" disabled={!body.trim() || add.isPending}>Comment</Button>
      </form>
      <div className="mt-2"><ErrorBox error={add.error} /></div>
    </Card>
  );
}
