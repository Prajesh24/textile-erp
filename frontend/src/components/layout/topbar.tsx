"use client";

import { useQuery } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { useDateMode } from "@/components/date-mode";
import { useUser } from "@/components/session";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import type { AppContext } from "@/lib/types";

export function Topbar() {
  const user = useUser();
  const router = useRouter();
  const { mode, setMode } = useDateMode();
  const { data: ctx } = useQuery({
    queryKey: ["core", "context"],
    queryFn: () => api<AppContext>("core/context/"),
  });

  async function logout() {
    try {
      await fetch("/auth/logout", { method: "POST" });
    } finally {
      toast.success("Signed out");
      router.replace("/login");
      router.refresh();
    }
  }

  return (
    <header className="flex h-14 items-center justify-between border-b bg-card px-4">
      <div className="text-sm text-muted-foreground">
        {ctx ? (
          <>
            <span
              className="font-medium text-foreground"
              title={mode === "bs" ? `AD: ${ctx.today_ad}` : `BS: ${ctx.today_bs}`}
            >
              {mode === "bs" ? `${ctx.today_bs} BS` : ctx.today_ad}
            </span>
            <span className="mx-2">·</span>
            FY {ctx.fiscal_year.label}
          </>
        ) : null}
      </div>
      <div className="flex items-center gap-3">
        <div
          className="flex overflow-hidden rounded-md border text-xs"
          role="group"
          aria-label="Date display"
        >
          {(["bs", "ad"] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={`px-2.5 py-1.5 font-medium ${mode === m ? "bg-primary text-primary-foreground" : "hover:bg-accent"}`}
            >
              {m.toUpperCase()}
            </button>
          ))}
        </div>
        <div className="text-right text-sm leading-tight">
          <div className="font-medium">{user.first_name || user.username}</div>
          <div className="text-xs text-muted-foreground">{user.role_label}</div>
        </div>
        <Button variant="ghost" size="icon" onClick={logout} aria-label="Sign out">
          <LogOut className="h-4 w-4" />
        </Button>
      </div>
    </header>
  );
}
