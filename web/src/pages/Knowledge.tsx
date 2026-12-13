import { useRef, useState } from "react";
import { useBusinessRules, useKnowledge, useUploadKnowledge } from "../api/hooks";
import { useAuth } from "../lib/auth";
import { humanize } from "../lib/format";
import { Badge, Button, Card, cx, Empty, ErrorBox, inputCls, Spinner } from "../components/ui";

const KINDS = ["", "business_rule", "prd", "doc", "runbook", "resolved_bug", "feedback"];

export default function KnowledgePage() {
  const { can } = useAuth();
  const [tab, setTab] = useState<"items" | "rules">("items");
  const [kind, setKind] = useState("");
  const [qText, setQText] = useState("");
  const [query, setQuery] = useState("");
  const [asOf, setAsOf] = useState("");
  const items = useKnowledge({ kind: kind || undefined, q: query || undefined, as_of: asOf || undefined });
  const rules = useBusinessRules();
  const upload = useUploadKnowledge();
  const fileRef = useRef<HTMLInputElement>(null);

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-xl font-semibold">Knowledge</h1>
        {(["items", "rules"] as const).map((t) => (
          <button key={t} onClick={() => setTab(t)} className={cx("rounded-md px-3 py-1.5 text-sm", tab === t ? "bg-indigo-600 text-white" : "hover:bg-slate-100 dark:hover:bg-slate-800")}>
            {t === "items" ? "Items" : "Business rules"}
          </button>
        ))}
        {can("knowledge.write") && (
          <>
            <input ref={fileRef} type="file" accept=".md,text/markdown" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
            <Button variant="secondary" onClick={() => fileRef.current?.click()} disabled={upload.isPending}>Upload markdown</Button>
          </>
        )}
      </div>
      {upload.isSuccess && <p className="mb-3 text-sm text-emerald-700 dark:text-emerald-300">Uploaded — the worker is embedding it (job {upload.data.job_id.slice(0, 8)}…). It appears here in a few seconds.</p>}
      <div className="mb-3"><ErrorBox error={upload.error} /></div>

      {tab === "items" ? (
        <>
          <form className="mb-4 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); setQuery(qText.trim()); }}>
            <input className={cx(inputCls, "max-w-md")} placeholder="Search (hybrid: semantic + full text)" value={qText} onChange={(e) => setQText(e.target.value)} aria-label="Search knowledge" />
            <select aria-label="Kind" className={cx(inputCls, "w-44")} value={kind} onChange={(e) => setKind(e.target.value)}>
              {KINDS.map((k) => <option key={k} value={k}>{k ? humanize(k) : "All kinds"}</option>)}
            </select>
            <label className="flex items-center gap-2 text-sm">as of <input type="date" className={cx(inputCls, "w-40")} value={asOf} onChange={(e) => setAsOf(e.target.value)} /></label>
            <Button type="submit">Search</Button>
            {query && <Button variant="ghost" type="button" onClick={() => { setQuery(""); setQText(""); }}>Clear</Button>}
          </form>
          {items.isLoading && <Spinner label="Loading…" />}
          <ErrorBox error={items.error} />
          {items.data?.length === 0 && <Empty>No items.</Empty>}
          <div className="grid gap-3 lg:grid-cols-2">
            {items.data?.map((k) => (
              <article key={k.id} className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="violet">{humanize(k.kind)}</Badge>
                  <Badge tone={k.authority >= 80 ? "green" : k.authority >= 50 ? "blue" : "slate"} title="Authority: business rule 100 · approved PRD 80 · doc 60 · runbook 50 · resolved bug 40 · ticket 30 · feedback 20 · chat 10">authority {k.authority}</Badge>
                  {k.stale && <Badge tone="red" title="Past its review date or effective window — re-verify with the owner">stale</Badge>}
                  {query && <span className="ml-auto text-xs text-slate-500">score {(k.score ?? 0).toFixed(3)}</span>}
                </div>
                <h3 className="mt-2 font-medium">{k.title}</h3>
                <p className="mt-1 line-clamp-4 whitespace-pre-line text-sm text-slate-600 dark:text-slate-400">{k.snippet}</p>
                <dl className="mt-2 grid grid-cols-2 gap-x-3 text-xs text-slate-500">
                  <dt>Effective</dt><dd>{k.effective_from ?? "—"} → {k.effective_to ?? "open"}</dd>
                  <dt>Owner</dt><dd>{k.owner ?? "—"}</dd>
                  <dt>Review due</dt><dd>{k.review_due_at ?? "—"}</dd>
                  <dt>Source</dt><dd className="truncate" title={k.source}>{k.source}</dd>
                </dl>
              </article>
            ))}
          </div>
        </>
      ) : (
        <Card title="Business rules (authority 100)">
          {rules.isLoading && <Spinner />}
          <ErrorBox error={rules.error} />
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500">
                <tr><th className="py-2 pr-3">Code</th><th className="py-2 pr-3">Rule</th><th className="py-2 pr-3">Domain</th><th className="py-2 pr-3">Params</th><th className="py-2 pr-3">Tags</th><th className="py-2 pr-3">Owner</th><th className="py-2">Effective</th></tr>
              </thead>
              <tbody>
                {rules.data?.map((r) => (
                  <tr key={r.id} className="border-t border-slate-100 align-top dark:border-slate-800">
                    <td className="py-2 pr-3 font-mono text-xs">{r.code}<div className="text-slate-500">v{r.version}</div></td>
                    <td className="py-2 pr-3"><div className="font-medium">{r.title}</div><div className="text-slate-600 dark:text-slate-400">{r.statement}</div></td>
                    <td className="py-2 pr-3">{r.domain}</td>
                    <td className="py-2 pr-3"><code className="text-xs">{JSON.stringify(r.params)}</code></td>
                    <td className="py-2 pr-3"><div className="flex flex-wrap gap-1">{r.tags.map((t) => <Badge key={t} tone={t === "compliance" ? "red" : "slate"}>{t}</Badge>)}</div></td>
                    <td className="py-2 pr-3">{humanize(r.owner_role)}</td>
                    <td className="py-2 text-xs">{r.effective_from} → {r.effective_to ?? "open"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
