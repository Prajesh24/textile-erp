"use client";

import { createContext, useContext } from "react";
import type { ModuleKey, User } from "@/lib/types";

const SessionContext = createContext<User | null>(null);

export function SessionProvider({ user, children }: { user: User; children: React.ReactNode }) {
  return <SessionContext.Provider value={user}>{children}</SessionContext.Provider>;
}

export function useUser(): User {
  const user = useContext(SessionContext);
  if (!user) throw new Error("useUser must be used inside <SessionProvider>");
  return user;
}

/** UI-level permission check. The backend remains the authority and enforces the same matrix. */
export function useCan(module: ModuleKey): boolean {
  return useUser().modules.includes(module);
}
