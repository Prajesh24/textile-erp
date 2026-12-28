"use client";

import { useQuery } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatBs } from "@/lib/bsdate";
import type { AppContext } from "@/lib/types";
import { cn } from "@/lib/utils";

type Mode = "bs" | "ad";
const KEY = "erp_date_mode";
const Ctx = createContext<{ mode: Mode; setMode: (m: Mode) => void }>({
  mode: "bs",
  setMode: () => {},
});

/** Per-user choice between BS and AD display, remembered in the browser. */
export function DateModeProvider({ children }: { children: React.ReactNode }) {
  const { data } = useQuery({
    queryKey: ["core", "context"],
    queryFn: () => api<AppContext>("core/context/"),
  });
  const [override, setOverride] = useState<Mode | null>(null);
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(KEY);
      if (saved === "bs" || saved === "ad") setOverride(saved);
    } catch {
      /* storage unavailable: fall back to the company default */
    }
  }, []);
  const mode: Mode = override ?? data?.default_date_display ?? "bs";
  const setMode = useCallback((m: Mode) => {
    setOverride(m);
    try {
      window.localStorage.setItem(KEY, m);
    } catch {
      /* ignore */
    }
  }, []);
  return <Ctx.Provider value={{ mode, setMode }}>{children}</Ctx.Provider>;
}

export const useDateMode = () => useContext(Ctx);

/** A date in the user's preferred calendar, with the other one in the tooltip. */
export function DateText({ value, className }: { value?: string | null; className?: string }) {
  const { mode } = useDateMode();
  if (!value) return <span className={className}>—</span>;
  const iso = String(value).slice(0, 10);
  const bs = formatBs(iso);
  const [main, other] =
    mode === "bs" && bs ? [`${bs} BS`, `AD ${iso}`] : [iso, bs ? `BS ${bs}` : ""];
  return (
    <span className={cn("whitespace-nowrap", className)} title={other}>
      {main}
    </span>
  );
}

/** Plain-string version for places that cannot render a component (facts lists, Excel). */
export function useFormatDate() {
  const { mode } = useDateMode();
  return (value?: string | null) => {
    if (!value) return "";
    const iso = String(value).slice(0, 10);
    return mode === "bs" ? (formatBs(iso) ? `${formatBs(iso)} BS` : iso) : iso;
  };
}

/** Small BS equivalent shown under an AD date input. */
export function BsHint({ value }: { value?: string }) {
  const bs = value ? formatBs(value) : "";
  return bs ? <p className="text-xs text-muted-foreground">BS {bs}</p> : null;
}
