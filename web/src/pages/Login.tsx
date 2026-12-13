import { useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { useAuth } from "../lib/auth";
import { Button, ErrorBox, Field, inputCls } from "../components/ui";

// Seed users (backend/resolve/seed/users.yaml). Listed in dev mode only.
const SEED_USERS = [
  ["requester@resolve.local", "Priya — requester, West-2"],
  ["requester2@resolve.local", "Kabir — requester, North"],
  ["opshead@resolve.local", "Ops Head — ops manager"],
  ["pm@resolve.local", "Product Manager"],
  ["engineer@resolve.local", "Engineer"],
  ["englead@resolve.local", "Engineering Lead"],
  ["compliance@resolve.local", "Compliance Lead"],
  ["admin@resolve.local", "Admin"],
];

export default function LoginPage() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 401 ? new Error("Wrong email or password.") : err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid min-h-screen place-items-center px-4">
      <div className="w-full max-w-md">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3 grid h-12 w-12 place-items-center rounded-xl bg-indigo-600 text-xl font-bold text-white">R</div>
          <h1 className="text-2xl font-semibold">Sign in to Resolve</h1>
          <p className="mt-1 text-sm text-slate-500">Describe a problem in your own words — the agent takes it from there.</p>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-lg border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
          <Field label="Email">
            <input className={inputCls} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </Field>
          <Field label="Password">
            <input className={inputCls} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </Field>
          <ErrorBox error={error} />
          <Button type="submit" className="w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
        </form>
        {import.meta.env.DEV && (
          <div className="mt-4 rounded-lg border border-dashed border-amber-400 bg-amber-50 p-4 text-sm dark:bg-amber-950">
            <div className="mb-2 font-medium">Dev mode — seed users (password = <code>SEED_USER_PASSWORD</code> from <code>infra/.env</code>)</div>
            <ul className="grid gap-1">
              {SEED_USERS.map(([em, label]) => (
                <li key={em}>
                  <button type="button" className="text-left text-indigo-700 hover:underline dark:text-indigo-300" onClick={() => setEmail(em)}>
                    {em}
                  </button>{" "}
                  <span className="text-slate-500">{label}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
