"use client";

import { useQuery } from "@tanstack/react-query";
import { Check, ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useDateMode } from "@/components/date-mode";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { adToBs, BS_MONTH_NAMES, bsToAd } from "@/lib/bsdate";
import { BS_MONTH_LENGTHS, BS_START_YEAR } from "@/lib/bs-data";
import { formatAmount } from "@/lib/format";
import { cn } from "@/lib/utils";

interface CalEvent {
  date: string;
  type: "payment_due" | "collect" | "shipment" | "expected";
  title: string;
  detail: string;
  amount: string | null;
  done: boolean;
  href: string;
}

const TYPE: Record<CalEvent["type"], { label: string; dot: string }> = {
  payment_due: { label: "Payment to make", dot: "bg-red-500" },
  collect: { label: "Money to collect", dot: "bg-green-600" },
  shipment: { label: "Shipment stage", dot: "bg-blue-500" },
  expected: { label: "Delivery expected", dot: "bg-purple-500" },
};
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const AD_MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
]; // fmt: skip

const DAY_MS = 86_400_000;
const utc = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d);
};
const toIso = (ms: number) => new Date(ms).toISOString().slice(0, 10);
const addDays = (iso: string, n: number) => toIso(utc(iso) + n * DAY_MS);
const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

interface Month {
  first: string; // AD ISO of the 1st
  days: number;
  title: string;
  subtitle: string;
}

/** The month containing `iso`, in BS or AD. */
function monthOf(iso: string, mode: "bs" | "ad"): Month {
  if (mode === "bs") {
    const b = adToBs(iso);
    if (b) {
      const first = bsToAd({ year: b.year, month: b.month, day: 1 })!;
      const days = BS_MONTH_LENGTHS[b.year - BS_START_YEAR][b.month - 1];
      const last = addDays(first, days - 1);
      const a1 = AD_MONTHS[Number(first.slice(5, 7)) - 1].slice(0, 3);
      const a2 = AD_MONTHS[Number(last.slice(5, 7)) - 1].slice(0, 3);
      return {
        first,
        days,
        title: `${BS_MONTH_NAMES[b.month - 1]} ${b.year} BS`,
        subtitle: a1 === a2 ? `${a1} ${first.slice(0, 4)}` : `${a1} – ${a2} ${last.slice(0, 4)}`,
      };
    }
  }
  const y = Number(iso.slice(0, 4));
  const m = Number(iso.slice(5, 7));
  const first = `${y}-${String(m).padStart(2, "0")}-01`;
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const b1 = adToBs(first);
  const b2 = adToBs(addDays(first, days - 1));
  return {
    first,
    days,
    title: `${AD_MONTHS[m - 1]} ${y}`,
    subtitle:
      b1 && b2
        ? `${BS_MONTH_NAMES[b1.month - 1]} – ${BS_MONTH_NAMES[b2.month - 1]} ${b2.year} BS`
        : "",
  };
}

export function DashboardCalendar() {
  const { mode } = useDateMode();
  const today = todayIso();
  const [anchor, setAnchor] = useState(today); // any day inside the month being shown
  const [selected, setSelected] = useState(today);
  const month = useMemo(() => monthOf(anchor, mode), [anchor, mode]);
  const last = addDays(month.first, month.days - 1);

  const { data } = useQuery({
    queryKey: ["dashboard", "calendar", month.first, last],
    queryFn: () => api<CalEvent[]>(`dashboard/calendar/?date_from=${month.first}&date_to=${last}`),
  });
  const byDay = new Map<string, CalEvent[]>();
  for (const e of data ?? []) byDay.set(e.date, [...(byDay.get(e.date) ?? []), e]);

  const lead = new Date(utc(month.first)).getUTCDay(); // empty cells before the 1st
  const cells: (string | null)[] = [
    ...Array<null>(lead).fill(null),
    ...Array.from({ length: month.days }, (_, i) => addDays(month.first, i)),
  ];
  const dayLabel = (iso: string) => {
    if (mode === "bs") return String(adToBs(iso)?.day ?? Number(iso.slice(8)));
    return String(Number(iso.slice(8)));
  };
  const otherLabel = (iso: string) => {
    if (mode === "bs") return String(Number(iso.slice(8)));
    return String(adToBs(iso)?.day ?? "");
  };
  const picked = byDay.get(selected) ?? [];
  const go = (delta: number) => {
    const next = delta > 0 ? addDays(last, 1) : addDays(month.first, -1);
    setAnchor(next);
  };

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0 pb-3">
        <div>
          <CardTitle className="text-base">{month.title}</CardTitle>
          <p className="text-xs text-muted-foreground">{month.subtitle}</p>
        </div>
        <div className="flex items-center gap-1">
          <Button variant="outline" size="icon" aria-label="Previous month" onClick={() => go(-1)}>
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setAnchor(today);
              setSelected(today);
            }}
          >
            Today
          </Button>
          <Button variant="outline" size="icon" aria-label="Next month" onClick={() => go(1)}>
            <ChevronRight className="h-4 w-4" />
          </Button>
        </div>
      </CardHeader>
      <CardContent className="grid gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <div>
          <div className="grid grid-cols-7 gap-1 text-center text-xs font-medium text-muted-foreground">
            {WEEKDAYS.map((d) => (
              <div key={d} className={cn("py-1", d === "Sat" && "text-red-600")}>
                {d}
              </div>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1">
            {cells.map((iso, i) => {
              if (!iso) return <div key={`b${i}`} />;
              const ev = byDay.get(iso) ?? [];
              const isToday = iso === today;
              const isSel = iso === selected;
              const sat = new Date(utc(iso)).getUTCDay() === 6;
              return (
                <button
                  key={iso}
                  type="button"
                  onClick={() => setSelected(iso)}
                  aria-label={`${iso}${ev.length ? `, ${ev.length} item${ev.length === 1 ? "" : "s"}` : ""}`}
                  aria-pressed={isSel}
                  className={cn(
                    "flex h-14 flex-col items-center justify-between rounded-md border p-1 text-sm transition hover:bg-accent",
                    isSel && "border-primary bg-primary/10",
                    isToday && !isSel && "border-primary/60",
                  )}
                >
                  <span className="flex items-baseline gap-1">
                    <span
                      className={cn(
                        "font-medium",
                        sat && "text-red-600",
                        isToday && "text-primary",
                      )}
                    >
                      {dayLabel(iso)}
                    </span>
                    <span className="text-[10px] text-muted-foreground">{otherLabel(iso)}</span>
                  </span>
                  <span className="flex gap-0.5">
                    {[...new Set(ev.map((e) => e.type))].map((t) => (
                      <span key={t} className={cn("h-1.5 w-1.5 rounded-full", TYPE[t].dot)} />
                    ))}
                  </span>
                </button>
              );
            })}
          </div>
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            {Object.values(TYPE).map((t) => (
              <span key={t.label} className="flex items-center gap-1.5">
                <span className={cn("h-2 w-2 rounded-full", t.dot)} /> {t.label}
              </span>
            ))}
          </div>
        </div>

        <div>
          <h3 className="mb-2 text-sm font-semibold">
            {selected === today ? "Today" : selected}
            {adToBs(selected) && (
              <span className="ml-2 font-normal text-muted-foreground">
                {adToBs(selected)!.day} {BS_MONTH_NAMES[adToBs(selected)!.month - 1]}{" "}
                {adToBs(selected)!.year} BS
              </span>
            )}
          </h3>
          {picked.length === 0 ? (
            <p className="text-sm text-muted-foreground">Nothing scheduled.</p>
          ) : (
            <ul className="space-y-2">
              {picked.map((e, i) => (
                <li key={i} className="flex gap-2 rounded-md border p-2 text-sm">
                  <span className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", TYPE[e.type].dot)} />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1 font-medium">
                      {e.done && <Check className="h-3.5 w-3.5 text-green-600" aria-label="Done" />}
                      {e.href ? (
                        <Link href={e.href} className="hover:underline">
                          {e.title}
                        </Link>
                      ) : (
                        e.title
                      )}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {e.detail}
                      {e.amount ? ` · NPR ${formatAmount(e.amount)}` : ""}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
