import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMessages, useSendMessage } from "../../api/hooks";
import type { Case, Message } from "../../api/types";
import type { ActivityItem } from "../../api/sse";
import { useAuth } from "../../lib/auth";
import { fmtTime } from "../../lib/format";
import { useUserName } from "../../lib/users";
import { Markdown } from "../../components/Markdown";
import { Button, cx, ErrorBox, Spinner } from "../../components/ui";

interface Live { connected: boolean; activity: ActivityItem[]; working: boolean }

/** Splits an ask_user message into the preface and questions with their "why" (shown on hover). */
function parseQuestions(body: string): { preface: string; questions: { text: string; why?: string }[] } {
  const lines = body.split("\n");
  const pre: string[] = [];
  const qs: { text: string; why?: string }[] = [];
  for (const raw of lines) {
    const why = raw.match(/^\s*_Why I'm asking:\s*(.*?)_?\s*$/);
    if (why) {
      if (qs.length) qs[qs.length - 1].why = why[1];
      else {
        while (pre.length && !pre[pre.length - 1].trim()) pre.pop();
        if (pre.length) qs.push({ text: pre.pop()!.trim(), why: why[1] });
      }
      continue;
    }
    const num = raw.match(/^\s*\d+\.\s+(.*)$/);
    if (num) { qs.push({ text: num[1] }); continue; }
    if (qs.length && raw.trim()) qs[qs.length - 1].text += `\n${raw.trim()}`;
    else if (!qs.length) pre.push(raw);
  }
  return { preface: pre.join("\n").trim(), questions: qs };
}

function Bubble({ m, mine, author }: { m: Message; mine: boolean; author: string }) {
  const meta = (m.meta ?? {}) as Record<string, unknown>;
  const isQuestions = meta.kind === "questions";
  const parsed = isQuestions ? parseQuestions(m.body) : null;
  if (m.author_type === "system") {
    return <div className="mx-auto max-w-[90%] rounded-md bg-slate-100 px-3 py-1.5 text-center text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">{m.body}</div>;
  }
  return (
    <div className={cx("flex flex-col", mine ? "items-end" : "items-start")}>
      <div className="mb-0.5 text-xs text-slate-500">
        {m.author_type === "agent" ? "Resolve agent" : author} · {fmtTime(m.created_at)}
      </div>
      <div className={cx(
        "max-w-[92%] rounded-lg px-3 py-2",
        m.author_type === "agent" ? "bg-indigo-50 text-slate-900 dark:bg-indigo-950 dark:text-slate-100" : "bg-slate-100 dark:bg-slate-800",
      )}>
        {parsed && parsed.questions.length ? (
          <>
            {parsed.preface && <Markdown>{parsed.preface}</Markdown>}
            <ol className="mt-1 list-decimal space-y-1.5 pl-5 text-sm">
              {parsed.questions.map((q, i) => (
                <li key={i} className="group">
                  <span title={q.why ? `Why I'm asking: ${q.why}` : undefined} className={q.why ? "cursor-help underline decoration-dotted underline-offset-4" : undefined}>
                    {q.text}
                  </span>
                  {q.why && <span className="ml-1 hidden text-xs italic text-slate-500 group-hover:inline group-focus-within:inline"> — why: {q.why}</span>}
                </li>
              ))}
            </ol>
          </>
        ) : m.author_type === "agent" ? (
          <Markdown>{m.body}</Markdown>
        ) : (
          <p className="whitespace-pre-wrap text-sm">{m.body}</p>
        )}
        {typeof meta.pr_url === "string" && <a href={meta.pr_url} target="_blank" rel="noreferrer" className="mt-1 block text-xs text-indigo-600 underline">Pull request ↗</a>}
      </div>
    </div>
  );
}

export function ChatThread({ caseObj, live }: { caseObj: Case; live: Live }) {
  const { user, can } = useAuth();
  const name = useUserName();
  const q = useMessages(caseObj.id);
  const send = useSendMessage(caseObj.id);
  const [text, setText] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const msgs = q.data ?? [];

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [msgs.length, live.activity.length]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    await send.mutateAsync(text.trim());
    setText("");
  };

  const recent = live.activity.slice(-6);
  const closed = caseObj.status === "closed";

  return (
    <section className="flex h-[calc(100vh-12rem)] min-h-[32rem] flex-col rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900" aria-label="Conversation">
      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {q.isLoading && <Spinner label="Loading conversation…" />}
        <ErrorBox error={q.error} />
        {[...msgs].sort((a, b) => a.created_at.localeCompare(b.created_at)).map((m) => (
          <Bubble key={m.id} m={m} mine={m.author_id === user?.id} author={name(m.author_id, m.author_type === "user" ? "User" : "")} />
        ))}
        {(live.working || recent.length > 0) && (
          <div className="rounded-md border border-dashed border-indigo-300 bg-indigo-50/50 p-2 text-xs dark:border-indigo-800 dark:bg-indigo-950/40" aria-live="polite">
            {live.working && <div className="mb-1 flex items-center gap-2 font-medium text-indigo-700 dark:text-indigo-300"><Spinner /> Agent is working…</div>}
            <ul className="space-y-0.5 font-mono text-slate-600 dark:text-slate-300">
              {recent.map((a) => <li key={a.id} className={cx(a.status && a.status !== "ok" && "text-rose-600")}>{fmtTime(a.ts)} {a.text}</li>)}
            </ul>
          </div>
        )}
        <div ref={endRef} />
      </div>
      {can("case.message") && (
        <form onSubmit={submit} className="border-t border-slate-200 p-3 dark:border-slate-800">
          <label htmlFor="reply" className="sr-only">Reply</label>
          <textarea
            id="reply"
            rows={3}
            className="w-full resize-none rounded-md border border-slate-300 bg-white p-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 dark:border-slate-700 dark:bg-slate-900"
            placeholder={closed ? "This case is closed." : "Reply to the agent…"}
            value={text}
            disabled={closed}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(e); }}
          />
          <div className="mt-2 flex items-center justify-between">
            <span className="text-xs text-slate-500">Ctrl+Enter to send</span>
            <Button type="submit" disabled={!text.trim() || send.isPending || closed}>Send</Button>
          </div>
          <ErrorBox error={send.error} />
        </form>
      )}
    </section>
  );
}
