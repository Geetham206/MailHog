import { useState } from "react";
import { useParams } from "react-router-dom";
import { useCase, usePrd, useTickets } from "../../api/hooks";
import { useCaseEvents } from "../../api/sse";
import { fmtDate, fmtUsd } from "../../lib/format";
import { useUserName } from "../../lib/users";
import { Badge, ErrorBox, Spinner, StatusBadge, Tabs, TypeBadge } from "../../components/ui";
import { ChatThread } from "./ChatThread";
import { ClassificationTab, CostTab, InvestigationTab, TicketsTab, TimelineTab, UnderstandingTab, ValidationTab } from "./tabs";
import { PrdTab } from "./PrdTab";

export default function CaseDetailPage() {
  const { id = "" } = useParams();
  const q = useCase(id);
  const live = useCaseEvents(id);
  const prd = usePrd(id);
  const tickets = useTickets({ case_id: id });
  const name = useUserName();
  const [tab, setTab] = useState("understanding");

  if (q.isLoading) return <Spinner label="Loading case…" />;
  if (q.error || !q.data) return <ErrorBox error={q.error ?? new Error("case not found")} />;
  const c = q.data;

  const tabs = [
    { key: "understanding", label: "Understanding" },
    { key: "classification", label: "Classification" },
    { key: "investigation", label: "Investigation" },
    { key: "prd", label: <>PRD{prd.data && <span className="ml-1 text-xs text-slate-400">v{prd.data.current_version}</span>}{!!prd.data?.conflicts?.length && <span className="ml-1 rounded-full bg-rose-600 px-1.5 text-xs text-white">!</span>}</> },
    { key: "tickets", label: <>Tickets{!!tickets.data?.length && <span className="ml-1 text-xs text-slate-400">{tickets.data.length}</span>}</> },
    { key: "validation", label: "Validation & follow-ups" },
    { key: "timeline", label: "Timeline" },
    { key: "cost", label: "Cost" },
  ];

  return (
    <div>
      <header className="mb-4 flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-mono text-slate-500">{c.display_id}</span>
            <TypeBadge type={c.classification_label ?? c.type} confidence={c.classification_confidence} />
            <StatusBadge status={c.status} />
            {c.priority && <Badge tone="amber">{c.priority}</Badge>}
            {c.duplicate_of_id && <Badge>duplicate</Badge>}
            <span
              className={`ml-1 inline-flex items-center gap-1 text-xs ${live.connected ? "text-emerald-600" : "text-slate-400"}`}
              title={live.connected ? "Live updates connected" : "Reconnecting to live updates…"}
            >
              <span className={`h-2 w-2 rounded-full ${live.connected ? "bg-emerald-500" : "bg-slate-400"}`} />
              {live.connected ? "live" : "offline"}
            </span>
          </div>
          <h1 className="mt-1 text-xl font-semibold">{c.title}</h1>
          <p className="text-xs text-slate-500">
            Raised by {name(c.requester_id)} · {fmtDate(c.created_at)} · cost {fmtUsd(c.cost_usd)} · {c.tokens_used.toLocaleString()} tokens
          </p>
        </div>
      </header>
      {c.summary && (
        <details className="mb-4 rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm dark:border-slate-800 dark:bg-slate-900">
          <summary className="cursor-pointer font-medium">Case summary</summary>
          <p className="mt-2 whitespace-pre-line text-slate-700 dark:text-slate-300">{c.summary}</p>
        </details>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <ChatThread caseObj={c} live={live} />
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <div className="px-3 pt-2"><Tabs tabs={tabs} active={tab} onChange={setTab} /></div>
          <div className="p-4">
            {tab === "understanding" && <UnderstandingTab caseId={id} />}
            {tab === "classification" && <ClassificationTab caseId={id} />}
            {tab === "investigation" && <InvestigationTab caseId={id} />}
            {tab === "prd" && <PrdTab caseId={id} />}
            {tab === "tickets" && <TicketsTab caseId={id} />}
            {tab === "validation" && <ValidationTab caseObj={c} />}
            {tab === "timeline" && <TimelineTab caseId={id} />}
            {tab === "cost" && <CostTab caseId={id} />}
          </div>
        </section>
      </div>
    </div>
  );
}
