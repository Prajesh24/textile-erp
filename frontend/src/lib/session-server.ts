import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";
import { ACCESS_COOKIE, BACKEND_URL } from "./auth-server";
import type { ModuleKey, User } from "./types";

/** Resolve the signed-in user from the access cookie, or redirect to /login. */
export const requireUser = cache(async (): Promise<User> => {
  const jar = await cookies();
  const token = jar.get(ACCESS_COOKIE)?.value;
  if (!token) redirect("/login");
  const res = await fetch(`${BACKEND_URL}/api/auth/me/`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  }).catch(() => null);
  if (!res || !res.ok) redirect("/login");
  return (await res.json()) as User;
});

/** Page guard: 404 unless the user's role grants the module (the API enforces the same rule). */
export async function requireModule(module: ModuleKey): Promise<User> {
  const user = await requireUser();
  if (!user.modules.includes(module)) notFound();
  return user;
}
