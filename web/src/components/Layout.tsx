import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useApprovals } from "../api/hooks";
import { useAuth } from "../lib/auth";
import { ROLE_LABEL } from "../lib/rbac";
import { NotificationsBell } from "./NotificationsBell";
import { Button, cx } from "./ui";

export function Layout({ children }: { children: ReactNode }) {
  const { user, logout, can } = useAuth();
  const approvals = useApprovals({ status: "pending", mine: true });
  const pending = can("approval.decide") ? approvals.data?.length ?? 0 : 0;
  const nav: { to: string; label: string; show: boolean; badge?: number }[] = [
    { to: "/", label: "New request", show: true },
    { to: "/cases", label: "Cases", show: true },
    { to: "/approvals", label: "Approvals", show: can("approval.decide"), badge: pending },
    { to: "/tickets", label: "Tickets", show: true },
    { to: "/knowledge", label: "Knowledge", show: true },
    { to: "/metrics", label: "Metrics", show: can("metrics.read") },
  ];
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-900/90">
        <div className="mx-auto flex max-w-[1500px] items-center gap-4 px-4 py-2">
          <NavLink to="/" className="flex items-center gap-2 font-semibold">
            <span className="grid h-7 w-7 place-items-center rounded-md bg-indigo-600 text-sm text-white">R</span>
            Resolve
          </NavLink>
          <nav className="flex flex-1 flex-wrap gap-1" aria-label="Main">
            {nav.filter((n) => n.show).map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.to === "/"}
                className={({ isActive }) =>
                  cx("rounded-md px-3 py-1.5 text-sm font-medium", isActive ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800")
                }
              >
                {n.label}
                {!!n.badge && <span className="ml-1.5 rounded-full bg-amber-500 px-1.5 text-xs text-white">{n.badge}</span>}
              </NavLink>
            ))}
          </nav>
          <NotificationsBell />
          <div className="text-right text-xs leading-tight">
            <div className="font-medium">{user?.name}</div>
            <div className="text-slate-500">{ROLE_LABEL[user?.role ?? ""]}{user?.team ? ` · ${user.team}` : ""}</div>
          </div>
          <Button variant="ghost" onClick={logout}>Sign out</Button>
        </div>
      </header>
      <main className="mx-auto max-w-[1500px] px-4 py-5">{children}</main>
    </div>
  );
}
