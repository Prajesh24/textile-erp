"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useDateMode } from "@/components/date-mode";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { formatCompact, formatMeters } from "@/lib/format";

interface Month {
  label: string;
  date_from: string;
  date_to: string;
  meters: number | string;
  rolls: number;
  parts: Record<string, number | string>;
}
interface Monthly {
  calendar: "bs" | "ad";
  group: "total" | "loom" | "quality";
  names: string[];
  months: Month[];
  totals: { meters: number | string; rolls: number };
}

// Categorical palette (validated: adjacent colorblind separation, lightness band). Fixed order.
const SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6"];
const OTHER = "#8a8a85";
const MAX_SERIES = SERIES.length;

const GROUPS = [
  { value: "total", label: "Total" },
  { value: "loom", label: "By loom" },
  { value: "quality", label: "By fabric type" },
];

export default function MonthlyProductionPage() {
  const { mode } = useDateMode();
  const [months, setMonths] = useState("12");
  const [group, setGroup] = useState<Monthly["group"]>("total");
  const { data, isLoading, error } = useQuery({
    queryKey: ["production-monthly", mode, months, group],
    queryFn: () =>
      api<Monthly>(`production/monthly/?calendar=${mode}&months=${months}&group=${group}`),
  });

  // The biggest series get their own color; the rest are folded into "Other".
  const names = data?.names ?? [];
  const shown = names.slice(0, MAX_SERIES);
  const folded = names.slice(MAX_SERIES);
  const series = folded.length ? [...shown, "Other"] : shown;
  const colorOf = (n: string) => (n === "Other" ? OTHER : SERIES[shown.indexOf(n)]);
  const chartData = (data?.months ?? []).map((m) => {
    const row: Record<string, number | string> = { label: m.label, rolls: m.rolls };
    for (const n of shown) row[n] = Number(m.parts[n] ?? 0);
    if (folded.length) row.Other = folded.reduce((s, n) => s + Number(m.parts[n] ?? 0), 0);
    return row;
  });

  const list = data?.months ?? [];
  const cur = list[list.length - 1];
  const prev = list[list.length - 2];
  const best = list.reduce<Month | null>(
    (b, m) => (!b || Number(m.meters) > Number(b.meters) ? m : b),
    null,
  );
  const change =
    cur && prev && Number(prev.meters) > 0
      ? ((Number(cur.meters) - Number(prev.meters)) / Number(prev.meters)) * 100
      : null;
  const empty = !!data && Number(data.totals.meters) === 0;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Monthly production"
        description="Fabric made each month. Rolls you add on a fabric card in Inventory are counted here automatically."
        actions={
          <Button variant="outline" asChild>
            <Link href="/inventory/rolls">Add rolls</Link>
          </Button>
        }
      />

      <div className="flex flex-wrap items-center gap-3">
        <Select
          aria-label="Period"
          className="w-44"
          value={months}
          onChange={(e) => setMonths(e.target.value)}
        >
          <option value="6">Last 6 months</option>
          <option value="12">Last 12 months</option>
          <option value="24">Last 24 months</option>
        </Select>
        <div
          className="flex overflow-hidden rounded-md border text-sm"
          role="group"
          aria-label="Group by"
        >
          {GROUPS.map((g) => (
            <button
              key={g.value}
              type="button"
              aria-pressed={group === g.value}
              onClick={() => setGroup(g.value as Monthly["group"])}
              className={`px-3 py-2 font-medium ${group === g.value ? "bg-primary text-primary-foreground" : "hover:bg-accent"}`}
            >
              {g.label}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>This month ({cur?.label})</CardDescription>
                <CardTitle className="text-2xl tabular-nums">
                  {formatMeters(cur?.meters ?? 0)} m
                </CardTitle>
                <p className="text-xs text-muted-foreground">{cur?.rolls ?? 0} rolls</p>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Last month ({prev?.label ?? "—"})</CardDescription>
                <CardTitle className="text-2xl tabular-nums">
                  {formatMeters(prev?.meters ?? 0)} m
                </CardTitle>
                <p className="text-xs text-muted-foreground">{prev?.rolls ?? 0} rolls</p>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Change from last month</CardDescription>
                <CardTitle
                  className={`text-2xl tabular-nums ${change === null ? "" : change >= 0 ? "text-green-700" : "text-destructive"}`}
                >
                  {change === null ? "—" : `${change >= 0 ? "+" : ""}${change.toFixed(1)}%`}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Best month</CardDescription>
                <CardTitle className="text-2xl tabular-nums">
                  {best && Number(best.meters) > 0 ? `${formatMeters(best.meters)} m` : "—"}
                </CardTitle>
                <p className="text-xs text-muted-foreground">
                  {best && Number(best.meters) > 0 ? best.label : ""}
                </p>
              </CardHeader>
            </Card>
          </div>

          <Card>
            <CardHeader className="pb-0">
              <CardTitle className="text-base">Meters made per month</CardTitle>
              <CardDescription>
                {group === "total"
                  ? "All looms and fabrics together"
                  : group === "loom"
                    ? "Split by loom"
                    : "Split by fabric type"}
              </CardDescription>
            </CardHeader>
            <CardContent className="h-80 pt-4">
              {empty ? (
                <div className="flex h-full items-center justify-center text-center text-sm text-muted-foreground">
                  No production in this period yet.
                  <br />
                  Add rolls on a fabric card (Inventory → Fabric in stock) and they will show here.
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData} margin={{ left: 0, right: 8, top: 4 }}>
                    <CartesianGrid
                      strokeDasharray="3 3"
                      vertical={false}
                      stroke="hsl(var(--border))"
                    />
                    <XAxis
                      dataKey="label"
                      tickLine={false}
                      axisLine={false}
                      fontSize={11}
                      interval={0}
                      angle={chartData.length > 8 ? -35 : 0}
                      textAnchor={chartData.length > 8 ? "end" : "middle"}
                      height={chartData.length > 8 ? 64 : 30}
                    />
                    <YAxis
                      tickFormatter={formatCompact}
                      tickLine={false}
                      axisLine={false}
                      fontSize={12}
                      width={52}
                    />
                    <Tooltip
                      cursor={{ fill: "hsl(var(--muted))" }}
                      formatter={(v, name) => [`${formatMeters(Number(v))} m`, name]}
                      labelFormatter={(l) => String(l)}
                    />
                    {series.length > 1 && (
                      <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
                    )}
                    {series.map((n, i) => (
                      <Bar
                        key={n}
                        dataKey={n}
                        stackId="m"
                        fill={group === "total" ? SERIES[0] : colorOf(n)}
                        stroke="hsl(var(--card))"
                        strokeWidth={group === "total" ? 0 : 2}
                        maxBarSize={44}
                        radius={i === series.length - 1 || group === "total" ? [4, 4, 0, 0] : 0}
                      />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>

          <Card className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b bg-muted/50 text-left text-xs uppercase text-muted-foreground">
                <tr>
                  <th className="px-3 py-2">Month</th>
                  <th className="px-3 py-2 text-right">Rolls</th>
                  <th className="px-3 py-2 text-right">Meters</th>
                  {group !== "total" &&
                    series.map((n) => (
                      <th key={n} className="px-3 py-2 text-right normal-case">
                        <span
                          className="mr-1.5 inline-block h-2 w-2 rounded-full"
                          style={{ background: colorOf(n) }}
                        />
                        {n}
                      </th>
                    ))}
                </tr>
              </thead>
              <tbody>
                {[...list].reverse().map((m) => (
                  <tr key={m.label} className="border-b last:border-0">
                    <td className="px-3 py-2 font-medium">{m.label}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{m.rolls}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatMeters(m.meters)}</td>
                    {group !== "total" &&
                      series.map((n) => {
                        const v =
                          n === "Other"
                            ? folded.reduce((s, k) => s + Number(m.parts[k] ?? 0), 0)
                            : Number(m.parts[n] ?? 0);
                        return (
                          <td
                            key={n}
                            className="px-3 py-2 text-right tabular-nums text-muted-foreground"
                          >
                            {v ? formatMeters(v) : "—"}
                          </td>
                        );
                      })}
                  </tr>
                ))}
              </tbody>
              <tfoot className="border-t bg-muted/30 font-medium">
                <tr>
                  <td className="px-3 py-2">Total</td>
                  <td className="px-3 py-2 text-right tabular-nums">{data.totals.rolls}</td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {formatMeters(data.totals.meters)}
                  </td>
                  {group !== "total" && series.map((n) => <td key={n} />)}
                </tr>
              </tfoot>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}
