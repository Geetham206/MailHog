import { useState, type DragEvent } from "react";
import { Link } from "react-router-dom";
import { usePatchTicket, useTickets, useUsers } from "../api/hooks";
import type { Ticket, TicketStatus } from "../api/types";
import { useAuth } from "../lib/auth";
import { ago, humanize } from "../lib/format";
import { Badge, cx, Empty, ErrorBox, inputCls, Spinner, StatusBadge } from "../components/ui";

const COLUMNS: TicketStatus[] = ["todo", "in_progress", "in_review", "blocked", "done", "wont_do"];

/** Kanban that simulates an external tracker. Dropping a card PATCHes the ticket → ownership flows. */
export default function TicketsBoardPage() {
  const { can } = useAuth();
  const editable = can("ticket.write");
  const q = useTickets({});
  const users = useUsers();
  const patch = usePatchTicket();
  const [kind, setKind] = useState("");
  const [over, setOver] = useState<string | null>(null);
  const tickets = (q.data ?? []).filter((t) => !kind || t.kind === kind);
  const keyToCase = new Map((q.data ?? []).map((t) => [t.key, t.case_id]));

  const onDrop = (status: TicketStatus) => (e: DragEvent) => {
    e.preventDefault();
    setOver(null);
    const id = e.dataTransfer.getData("text/ticket-id");
    const t = tickets.find((x) => x.id === id);
    if (t && t.status !== status) patch.mutate({ id, status });
  };

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-xl font-semibold">Tickets</h1>
        <span className="text-xs text-slate-500">{editable ? "Drag cards between columns to change status." : "Read-only for your role."}</span>
        <select aria-label="Kind" className={cx(inputCls, "w-36")} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">All kinds</option>
          {["epic", "story", "task", "bug"].map((k) => <option key={k}>{k}</option>)}
        </select>
      </div>
      {q.isLoading && <Spinner label="Loading tickets…" />}
      <ErrorBox error={q.error ?? patch.error} />
      {!q.isLoading && !q.data?.length && <Empty>No tickets yet. They are generated from approved PRDs.</Empty>}
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-6">
        {COLUMNS.map((col) => {
          const items = tickets.filter((t) => t.status === col);
          return (
            <section
              key={col}
              aria-label={humanize(col)}
              onDragOver={(e) => { if (editable) { e.preventDefault(); setOver(col); } }}
              onDragLeave={() => setOver(null)}
              onDrop={editable ? onDrop(col) : undefined}
              className={cx("min-h-[12rem] rounded-lg bg-slate-100 p-2 dark:bg-slate-900", over === col && "ring-2 ring-indigo-500")}
            >
              <h2 className="mb-2 flex justify-between px-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{humanize(col)}<span>{items.length}</span></h2>
              <div className="space-y-2">
                {items.map((t) => (
                  <TicketCard key={t.id} t={t} draggable={editable} assignee={users.data?.find((u) => u.id === t.assignee_id)?.name} caseOf={keyToCase} />
                ))}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}

function TicketCard({ t, draggable, assignee, caseOf }: { t: Ticket; draggable: boolean; assignee?: string; caseOf: Map<string, string> }) {
  const blockers = (t.links ?? []).filter((l) => (l.kind === "blocks" && l.direction === "in") || (l.kind === "depends_on" && l.direction === "out"));
  return (
    <article
      draggable={draggable}
      onDragStart={(e) => e.dataTransfer.setData("text/ticket-id", t.id)}
      className={cx("rounded-md border border-slate-200 bg-white p-2.5 text-sm shadow-sm dark:border-slate-700 dark:bg-slate-800", draggable && "cursor-grab active:cursor-grabbing")}
    >
      <div className="flex items-center justify-between text-xs">
        <span className="font-mono text-slate-500">{t.key}</span>
        <Badge tone={t.kind === "epic" ? "violet" : t.kind === "story" ? "blue" : t.kind === "bug" ? "red" : "slate"}>{t.kind}</Badge>
      </div>
      <div className="mt-1 line-clamp-3 font-medium">{t.title}</div>
      {blockers.length > 0 && (
        <div className="mt-1 text-xs text-rose-700 dark:text-rose-300">
          blocked by {blockers.map((b) => b.ticket).join(", ")}
        </div>
      )}
      <div className="mt-2 flex items-center justify-between text-xs text-slate-500">
        <Link to={`/cases/${t.case_id}`} className="text-indigo-600">case</Link>
        <span>{assignee ?? "unassigned"} · {ago(t.updated_at)}</span>
      </div>
      {caseOf.size === 0 && <StatusBadge status={t.status} />}
    </article>
  );
}
