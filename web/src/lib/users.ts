import { useUsers } from "../api/hooks";
import { useAuth } from "./auth";

/** Resolves user ids to names. `/users` lists non-requesters; the current user is always known. */
export function useUserName() {
  const { user } = useAuth();
  const users = useUsers();
  const map = new Map<string, string>();
  for (const u of users.data ?? []) map.set(u.id, u.name);
  if (user) map.set(user.id, user.name);
  return (id?: string | null, fallback = "Requester") => (id ? map.get(id) ?? fallback : "—");
}
