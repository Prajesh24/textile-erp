"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { DashboardCalendar } from "@/components/dashboard-calendar";
import { DateText } from "@/components/date-mode";
import { PageHeader } from "@/components/page-header";
import { useUser } from "@/components/session";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { formatAmount, formatCompact, formatMeters } from "@/lib/format";
import { cn } from "@/lib/utils";

type N = number | string;
interface Dashboard {
  role: string;
  today: string;
  today_bs: string;
  fiscal_year: string;
  sections: {
    production?: {
      meters_today: N;
      shifts_today: number;
      looms: { code: string; status: string; meters: N }[];
      status_counts: Record<string, number>;
    };
    stock?: {
      rolls: number;
      meters: N;
      value?: N;
      top_variants: { sku: string; quality: string; color: string; meters: N; rolls: number }[];
      top_qualities: { name: string; meters: N }[];
      top_colors: { name: string; meters: N }[];
    };
    low_stock?: {
      count: number;
      items: {
        kind: string;
        code: string;
        name: string;
        on_hand: N;
        reorder_level: N;
        unit: string;
      }[];
    };
    sales?: {
      today: N;
      month: N;
      month_label: string;
      fiscal_year: N;
      fiscal_year_label: string;
      invoices_today: number;
      monthly: { label: string; sales: N }[];
    };
    receivables?: {
      outstanding: N;
      overdue_total: N;
      overdue_count: number;
      overdue_customers: { customer: string; amount: N; oldest_days: number }[];
    };
    payables?: {
      outstanding: N;
      due_total: N;
      due_invoices: {
        supplier: string;
        number: string;
        due_date: string;
        amount: N;
        overdue: boolean;
      }[];
    };
    cash_bank?: { total: N; accounts: { name: string; balance: N }[] };
    profit?: { month_label: string; sales: N; cogs: N; gross_profit: N; margin_pct: N };
  };
}

const LOOM_COLOR: Record<string, string> = {
  running: "bg-green-500",
  idle: "bg-slate-400",
  maintenance: "bg-amber-500",
  breakdown: "bg-red-500",
};

function Stat({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  tone?: "bad" | "good";
}) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardDescription>{label}</CardDescription>
        <CardTitle
          className={cn(
            "text-2xl tabular-nums",
            tone === "bad" && "text-destructive",
            tone === "good" && "text-green-700",
          )}
        >
          {value}
        </CardTitle>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </CardHeader>
    </Card>
  );
}

function Section({
  title,
  href,
  children,
}: {
  title: string;
  href?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h2 className="text-lg font-semibold">{title}</h2>
        {href && (
          <Link href={href} className="text-sm text-primary hover:underline">
            View all
          </Link>
        )}
      </div>
      {children}
    </section>
  );
}

function BarList({ rows, unit = "m" }: { rows: { name: string; value: number }[]; unit?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2">
      {rows.map((r) => (
        <li key={r.name}>
          <div className="flex justify-between text-sm">
            <span>{r.name}</span>
            <span className="tabular-nums text-muted-foreground">
              {formatMeters(r.value)} {unit}
            </span>
          </div>
          <div className="h-2 rounded bg-muted">
            <div
              className="h-2 rounded bg-primary"
              style={{ width: `${(r.value / max) * 100}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

export default function DashboardPage() {
  const user = useUser();
  const { data, isLoading, error } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api<Dashboard>("dashboard/"),
    refetchInterval: 120_000,
  });
  const s = data?.sections ?? {};

  return (
    <div className="space-y-8">
      <PageHeader
        title={`Welcome, ${user.first_name || user.username}`}
        description={
          data
            ? `${data.today_bs} BS · FY ${data.fiscal_year} · ${user.role_label}`
            : user.role_label
        }
      />
      {isLoading && <p className="text-sm text-muted-foreground">Loading dashboard…</p>}
      {error && <p className="text-sm text-destructive">{error.message}</p>}

      <Section title="Calendar">
        <DashboardCalendar />
      </Section>

      {s.production && (
        <Section title="Production today" href="/production/loom-board">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <Stat
              label="Meters woven today"
              value={formatMeters(s.production.meters_today)}
              hint={`${s.production.shifts_today} shifts confirmed`}
            />
            {(["running", "idle", "maintenance", "breakdown"] as const).map((st) => (
              <Stat key={st} label={`Looms ${st}`} value={s.production!.status_counts[st] ?? 0} />
            ))}
          </div>
          <div
            className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7"
            aria-label="Loom status"
          >
            {s.production.looms.map((l) => (
              <div
                key={l.code}
                className="flex items-center justify-between rounded-md border bg-card px-3 py-2 text-sm"
                title={`${l.code}: ${l.status}`}
              >
                <span className="flex items-center gap-2">
                  <span
                    className={cn("h-2.5 w-2.5 rounded-full", LOOM_COLOR[l.status])}
                    aria-hidden
                  />
                  {l.code.replace("Loom-", "L")}
                </span>
                <span className="tabular-nums text-muted-foreground">{formatMeters(l.meters)}</span>
              </div>
            ))}
          </div>
        </Section>
      )}

      {s.sales && (
        <Section title="Sales" href="/sales">
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat
              label="Today"
              value={`NPR ${formatCompact(s.sales.today)}`}
              hint={`${s.sales.invoices_today} invoices`}
            />
            <Stat
              label={`This month (${s.sales.month_label})`}
              value={`NPR ${formatCompact(s.sales.month)}`}
            />
            <Stat
              label={`This fiscal year (${s.sales.fiscal_year_label})`}
              value={`NPR ${formatCompact(s.sales.fiscal_year)}`}
            />
          </div>
          <Card>
            <CardHeader className="pb-0">
              <CardTitle className="text-base">Month-wise net sales (taxable, NPR)</CardTitle>
            </CardHeader>
            <CardContent className="h-64 pt-4">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={s.sales.monthly.map((m) => ({ label: m.label, sales: Number(m.sales) }))}
                  margin={{ left: 0, right: 8, top: 4 }}
                >
                  <CartesianGrid
                    strokeDasharray="3 3"
                    vertical={false}
                    stroke="hsl(var(--border))"
                  />
                  <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} />
                  <YAxis
                    tickFormatter={formatCompact}
                    tickLine={false}
                    axisLine={false}
                    fontSize={12}
                    width={56}
                  />
                  <Tooltip formatter={(v) => [`NPR ${formatAmount(String(v))}`, "Net sales"]} />
                  <Bar dataKey="sales" fill="hsl(var(--primary))" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        </Section>
      )}

      {(s.receivables || s.payables || s.cash_bank || s.profit) && (
        <Section title="Money">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {s.cash_bank && (
              <Stat
                label="Cash and bank"
                value={`NPR ${formatCompact(s.cash_bank.total)}`}
                hint={s.cash_bank.accounts
                  .map((a) => `${a.name.replace(/ - .*/, "")}: ${formatCompact(a.balance)}`)
                  .join(" · ")}
              />
            )}
            {s.profit && (
              <Stat
                label={`Gross profit (${s.profit.month_label})`}
                value={`NPR ${formatCompact(s.profit.gross_profit)}`}
                hint={`${s.profit.margin_pct}% margin on ${formatCompact(s.profit.sales)} sales`}
                tone={Number(s.profit.gross_profit) < 0 ? "bad" : "good"}
              />
            )}
            {s.receivables && (
              <Stat
                label="Receivables outstanding"
                value={`NPR ${formatCompact(s.receivables.outstanding)}`}
                hint={`${formatCompact(s.receivables.overdue_total)} overdue`}
                tone={Number(s.receivables.overdue_total) > 0 ? "bad" : undefined}
              />
            )}
            {s.payables && (
              <Stat
                label="Payables outstanding"
                value={`NPR ${formatCompact(s.payables.outstanding)}`}
                hint={`${formatCompact(s.payables.due_total)} due within 7 days`}
              />
            )}
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {s.receivables && s.receivables.overdue_customers.length > 0 && (
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-base">Overdue customers</CardTitle>
                </CardHeader>
                <CardContent>
                  <ul className="divide-y text-sm">
                    {s.receivables.overdue_customers.map((c) => (
                      <li key={c.customer} className="flex justify-between py-2">
                        <span>
                          {c.customer} <Badge variant="danger">{c.oldest_days} days late</Badge>
                        </span>
                        <span className="tabular-nums">NPR {formatAmount(String(c.amount))}</span>
                      </li>
                    ))}
                  </ul>
                </CardContent>
              </Card>
            )}
            {s.payables && s.payables.due_invoices.length > 0 && (
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-base">Payables due</CardTitle>
                </CardHeader>
                <CardContent>
                  <ul className="divide-y text-sm">
                    {s.payables.due_invoices.map((i) => (
                      <li key={i.number} className="flex justify-between py-2">
                        <span>
                          {i.supplier} · <DateText value={i.due_date} />{" "}
                          {i.overdue && <Badge variant="danger">overdue</Badge>}
                        </span>
                        <span className="tabular-nums">NPR {formatAmount(String(i.amount))}</span>
                      </li>
                    ))}
                  </ul>
                </CardContent>
              </Card>
            )}
          </div>
        </Section>
      )}

      {s.stock && (
        <Section title="Finished fabric stock" href="/inventory">
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Rolls in stock" value={s.stock.rolls} />
            <Stat label="Meters in stock" value={formatMeters(s.stock.meters)} />
            {s.stock.value !== undefined && (
              <Stat label="Stock value" value={`NPR ${formatCompact(s.stock.value)}`} />
            )}
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-base">Top qualities (meters)</CardTitle>
              </CardHeader>
              <CardContent>
                <BarList
                  rows={s.stock.top_qualities.map((q) => ({
                    name: q.name,
                    value: Number(q.meters),
                  }))}
                />
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-base">Top colors (meters)</CardTitle>
              </CardHeader>
              <CardContent>
                <BarList
                  rows={s.stock.top_colors.map((q) => ({ name: q.name, value: Number(q.meters) }))}
                />
              </CardContent>
            </Card>
          </div>
        </Section>
      )}

      {s.low_stock && s.low_stock.count > 0 && (
        <Section title={`Low-stock alerts (${s.low_stock.count})`} href="/reports/low-stock">
          <Card>
            <CardContent className="pt-6">
              <ul className="divide-y text-sm">
                {s.low_stock.items.map((i) => (
                  <li key={i.code} className="flex justify-between py-2">
                    <span>
                      <Badge variant={i.kind === "Fabric" ? "default" : "warning"}>{i.kind}</Badge>{" "}
                      {i.code} · {i.name}
                    </span>
                    <span className="tabular-nums text-muted-foreground">
                      {formatMeters(i.on_hand)} / {formatMeters(i.reorder_level)} {i.unit}
                    </span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </Section>
      )}
    </div>
  );
}
