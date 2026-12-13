// useCaseEvents(caseId): EventSource on /api/cases/{id}/events?token=…, auto-reconnect with backoff,
// invalidates the relevant queries per event type (CONTRACTS §11.1) and keeps a short live activity feed.
import { useEffect, useRef, useState } from "react";
import { useQueryClient, type QueryKey } from "@tanstack/react-query";
import { sseUrl } from "./client";
import { qk } from "./hooks";

export const SSE_EVENT_TYPES = [
  "message.created",
  "agent.progress",
  "tool.started",
  "tool.finished",
  "classification.updated",
  "status.changed",
  "understanding.updated",
  "approval.requested",
  "approval.decided",
  "investigation.updated",
  "prd.updated",
  "conflict.raised",
  "ticket.updated",
  "notification.created",
] as const;

export interface ActivityItem {
  id: number;
  ts: string;
  type: string;
  text: string;
  status?: string;
}

interface Envelope {
  case_id?: string;
  type?: string;
  data?: Record<string, unknown>;
  ts?: string;
}

function keysFor(caseId: string, type: string): QueryKey[] {
  const base: QueryKey[] = [qk.audit(caseId)];
  switch (type) {
    case "message.created":
      return [...base, qk.messages(caseId)];
    case "tool.finished":
      return [...base, qk.toolCalls(caseId), qk.usage(caseId)];
    case "agent.progress":
      return [qk.usage(caseId)];
    case "classification.updated":
      return [...base, qk.classifications(caseId), qk.case(caseId), ["cases"]];
    case "status.changed":
      return [...base, qk.case(caseId), ["cases"], qk.validations(caseId), qk.followUps(caseId)];
    case "understanding.updated":
      return [...base, qk.understanding(caseId), qk.case(caseId)];
    case "approval.requested":
    case "approval.decided":
      return [...base, ["approvals"], qk.case(caseId)];
    case "investigation.updated":
      return [...base, qk.investigation(caseId)];
    case "prd.updated":
    case "conflict.raised":
      return [...base, qk.prd(caseId), ["prd"], ["tickets"]];
    case "ticket.updated":
      return [...base, ["tickets"]];
    case "notification.created":
      return [qk.notifications];
    default:
      return base;
  }
}

function describe(type: string, data: Record<string, unknown>): string {
  const d = data ?? {};
  switch (type) {
    case "agent.progress":
      return String(d.text ?? "working…");
    case "tool.started":
      return `→ ${String(d.tool)}`;
    case "tool.finished":
      return `✓ ${String(d.tool)}${d.status && d.status !== "ok" ? ` (${String(d.status)})` : ""}${d.summary ? ` — ${String(d.summary).slice(0, 140)}` : ""}`;
    case "classification.updated":
      return `Classified as ${String(d.label)}${d.confidence !== undefined ? ` (${Math.round(Number(d.confidence) * 100)}%)` : ""}`;
    case "status.changed":
      return `Status: ${String(d.from)} → ${String(d.to)}`;
    case "approval.requested":
      return `Approval requested (${String(d.subject_type ?? "")})`;
    case "approval.decided":
      return `Approval ${String(d.group_outcome ?? d.status ?? "decided")}`;
    case "investigation.updated":
      return "Investigation updated";
    case "understanding.updated":
      return `Understanding updated (${String(d.what ?? "")})`;
    case "prd.updated":
      return `PRD updated${d.change ? ` (${String(d.change)})` : ""}`;
    case "conflict.raised":
      return "Conflict raised on an agreed decision";
    case "ticket.updated":
      return "Ticket updated";
    case "message.created":
      return "New message";
    case "notification.created":
      return "Notification";
    default:
      return type;
  }
}

export function useCaseEvents(caseId: string | undefined) {
  const qc = useQueryClient();
  const [connected, setConnected] = useState(false);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [working, setWorking] = useState(false);
  const seq = useRef(0);

  useEffect(() => {
    if (!caseId) return;
    let es: EventSource | null = null;
    let stopped = false;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let idleTimer: ReturnType<typeof setTimeout> | undefined;

    const bumpWorking = (on: boolean) => {
      clearTimeout(idleTimer);
      setWorking(on);
      // Safety net: if the stream goes quiet for 90 s, stop showing the spinner.
      if (on) idleTimer = setTimeout(() => setWorking(false), 90_000);
    };

    const handle = (type: string) => (ev: MessageEvent) => {
      let env: Envelope = {};
      try {
        env = JSON.parse(ev.data);
      } catch {
        /* ignore */
      }
      const data = (env.data ?? {}) as Record<string, unknown>;
      for (const key of keysFor(caseId, type)) qc.invalidateQueries({ queryKey: key });
      if (type === "agent.progress") bumpWorking(data.phase !== "finished");
      else if (type === "tool.started" || type === "tool.finished") bumpWorking(true);
      if (type !== "notification.created") {
        const item: ActivityItem = {
          id: ++seq.current,
          ts: env.ts ?? new Date().toISOString(),
          type,
          text: describe(type, data),
          status: typeof data.status === "string" ? data.status : undefined,
        };
        setActivity((prev) => [...prev.slice(-79), item]);
      }
    };

    const connect = () => {
      if (stopped) return;
      es = new EventSource(sseUrl(caseId));
      es.addEventListener("ready", () => {
        retry = 0;
        setConnected(true);
      });
      for (const t of SSE_EVENT_TYPES) es.addEventListener(t, handle(t) as EventListener);
      es.onerror = () => {
        setConnected(false);
        es?.close();
        if (stopped) return;
        retry += 1;
        const delay = Math.min(30_000, 1000 * 2 ** Math.min(retry, 5));
        timer = setTimeout(connect, delay);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearTimeout(idleTimer);
      es?.close();
      setConnected(false);
      setActivity([]);
      setWorking(false);
    };
  }, [caseId, qc]);

  return { connected, activity, working };
}
