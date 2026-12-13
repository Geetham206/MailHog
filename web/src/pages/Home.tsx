import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useCases, useCreateCase } from "../api/hooks";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import { Button, ErrorBox, StatusBadge, TypeBadge } from "../components/ui";

// Examples from the problem statement (P-1) and the demo scenarios.
const EXAMPLES = [
  "The collection dashboard is showing incorrect numbers.",
  "Customers are not receiving WhatsApp messages",
  "The dialer is very slow",
  "We need an option to download reports",
  "Collection numbers are not matching the bank settlement",
  "We need AI to improve agent productivity.",
  "The system is not allowing agents to call customers after 7 PM. Please fix this.",
  "We are seeing duplicate collections for some accounts",
];

export default function HomePage() {
  const { user } = useAuth();
  const [text, setText] = useState("");
  const create = useCreateCase();
  const nav = useNavigate();
  const mine = useCases({ scope: "mine" });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    const c = await create.mutateAsync(text.trim());
    nav(`/cases/${c.id}`);
  };

  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="mt-6 text-2xl font-semibold">Hi {user?.name?.split(" ")[0]}, what's going wrong?</h1>
      <p className="mt-1 text-sm text-slate-500">
        No forms. Write it the way you'd tell a colleague — the agent will look into it, ask only what it can't find out itself, and keep you posted.
      </p>
      <form onSubmit={submit} className="mt-5">
        <label htmlFor="req" className="sr-only">Describe the problem in your own words</label>
        <textarea
          id="req"
          className="h-40 w-full resize-y rounded-lg border border-slate-300 bg-white p-4 text-base shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 dark:border-slate-700 dark:bg-slate-900"
          placeholder="Describe the problem in your own words"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(e); }}
        />
        <div className="mt-2 flex flex-wrap gap-2">
          {EXAMPLES.map((ex) => (
            <button
              type="button"
              key={ex}
              onClick={() => setText(ex)}
              className="rounded-full border border-slate-300 bg-white px-3 py-1 text-xs text-slate-700 hover:border-indigo-400 hover:text-indigo-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
            >
              {ex}
            </button>
          ))}
        </div>
        <div className="mt-4 flex items-center gap-3">
          <Button type="submit" disabled={!text.trim() || create.isPending}>{create.isPending ? "Creating…" : "Submit request"}</Button>
          <span className="text-xs text-slate-500">Ctrl+Enter to submit</span>
        </div>
        <div className="mt-3"><ErrorBox error={create.error} /></div>
      </form>

      {!!mine.data?.length && (
        <section className="mt-10">
          <h2 className="mb-2 text-sm font-semibold text-slate-600 dark:text-slate-300">Your recent requests</h2>
          <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900">
            {mine.data.slice(0, 6).map((c) => (
              <li key={c.id}>
                <button onClick={() => nav(`/cases/${c.id}`)} className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-slate-50 dark:hover:bg-slate-800">
                  <span className="font-mono text-xs text-slate-500">{c.display_id}</span>
                  <span className="flex-1 truncate text-sm">{c.title}</span>
                  <TypeBadge type={c.type} />
                  <StatusBadge status={c.status} />
                  <span className="w-20 text-right text-xs text-slate-500">{ago(c.updated_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
