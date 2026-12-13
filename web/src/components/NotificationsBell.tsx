import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMarkRead, useNotifications } from "../api/hooks";
import { ago } from "../lib/format";
import { cx } from "./ui";

/** Unread count + dropdown. Refreshed by polling and by SSE `notification.created` on case pages. */
export function NotificationsBell() {
  const [open, setOpen] = useState(false);
  const q = useNotifications(true);
  const markRead = useMarkRead();
  const ref = useRef<HTMLDivElement>(null);
  const items = q.data ?? [];
  const unread = items.filter((n) => !n.read_at).length;

  useEffect(() => {
    const onDoc = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  return (
    <div className="relative" ref={ref}>
      <button
        className="relative rounded-md p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
        aria-label={`Notifications (${unread} unread)`}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.7 21a2 2 0 0 1-3.4 0" />
        </svg>
        {unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 min-w-[1.1rem] rounded-full bg-rose-600 px-1 text-center text-[0.65rem] font-semibold text-white">{unread}</span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-96 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg dark:border-slate-700 dark:bg-slate-900">
          <div className="border-b border-slate-200 px-3 py-2 text-sm font-semibold dark:border-slate-700">Notifications</div>
          <ul className="max-h-[28rem] overflow-auto">
            {items.length === 0 && <li className="px-3 py-6 text-center text-sm text-slate-500">Nothing yet.</li>}
            {items.map((n) => (
              <li key={n.id} className={cx("border-b border-slate-100 px-3 py-2 text-sm dark:border-slate-800", !n.read_at && "bg-indigo-50/60 dark:bg-indigo-950/40")}>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-medium">{n.title}</div>
                    <div className="line-clamp-3 whitespace-pre-line text-xs text-slate-600 dark:text-slate-400">{n.body}</div>
                    <div className="mt-1 flex gap-3 text-xs text-slate-500">
                      <span>{ago(n.created_at)}</span>
                      {n.case_id && <Link to={`/cases/${n.case_id}`} className="text-indigo-600" onClick={() => setOpen(false)}>Open case</Link>}
                    </div>
                  </div>
                  {!n.read_at && (
                    <button className="shrink-0 text-xs text-indigo-600" onClick={() => markRead.mutate(n.id)}>Mark read</button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
