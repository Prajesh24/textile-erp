"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { ReportTable, formatCell, type ReportData } from "@/components/report-table";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { formatAmount, formatMeters } from "@/lib/format";

interface Fabric {
  id: number;
  quality: string;
  color: string;
  reed_pick: string;
  rolls: number;
  meters: number | string;
}
interface Yarn {
  id: number;
  name: string;
  count: string;
  color: string;
  company: string;
  unit: string;
  qty: number | string;
}

const bags = (v: number | string) => {
  const n = Number(v);
  return Number.isInteger(n) ? String(n) : formatAmount(n);
};
const unitName = (y: Yarn) => (y.unit === "bag" ? (Number(y.qty) === 1 ? "bag" : "bags") : y.unit);

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardDescription>{label}</CardDescription>
        <CardTitle className="text-2xl tabular-nums">{value}</CardTitle>
        {sub && <p className="text-xs text-muted-foreground">{sub}</p>}
      </CardHeader>
    </Card>
  );
}

export default function InventoryOverview() {
  const fabric = useQuery({
    queryKey: ["fabric-stock"],
    queryFn: () => api<Fabric[]>("inventory/fabric-stock/"),
  });
  const yarn = useQuery({
    queryKey: ["yarn-stock"],
    queryFn: () => api<Yarn[]>("inventory/yarn-stock/"),
  });
  const summary = useQuery({
    queryKey: ["report", "stock-summary"],
    queryFn: () => api<ReportData>("reports/stock-summary/"),
  });
  const low = useQuery({
    queryKey: ["report", "low-stock"],
    queryFn: () => api<ReportData>("reports/low-stock/"),
  });

  const fabrics = fabric.data ?? [];
  const yarns = yarn.data ?? [];
  const meters = fabrics.reduce((s, f) => s + Number(f.meters), 0);
  const rolls = fabrics.reduce((s, f) => s + f.rolls, 0);
  const yarnBags = yarns.filter((y) => y.unit === "bag").reduce((s, y) => s + Number(y.qty), 0);
  const value =
    summary.data?.totals && "value" in summary.data.totals ? summary.data.totals.value : null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Inventory"
        description="Yarn and fabric in stock at a glance. Open Yarn or Fabric in stock to add or subtract."
        actions={
          <Button variant="outline" asChild>
            <Link href="/reports">All stock reports</Link>
          </Button>
        }
      />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Tile
          label="Fabric in stock"
          value={fabric.data ? `${formatMeters(meters)} m` : "…"}
          sub={fabric.data ? `${rolls} roll${rolls === 1 ? "" : "s"}` : undefined}
        />
        <Tile
          label="Yarn in stock"
          value={yarn.data ? `${bags(yarnBags)} bags` : "…"}
          sub={yarn.data ? `${yarns.length} yarn${yarns.length === 1 ? "" : "s"}` : undefined}
        />
        {value !== null && <Tile label="Fabric value (NPR)" value={formatCell("money", value)} />}
        <Tile label="Low-stock items" value={low.data ? String(low.data.rows.length) : "…"} />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section>
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-lg font-semibold">Fabric</h2>
            <Link href="/inventory/rolls" className="text-sm text-primary hover:underline">
              Open fabric in stock
            </Link>
          </div>
          <Card>
            <CardContent className="divide-y p-0">
              {fabric.isLoading && <p className="p-4 text-sm text-muted-foreground">Loading…</p>}
              {fabric.data && fabrics.length === 0 && (
                <p className="p-4 text-sm text-muted-foreground">No fabric yet.</p>
              )}
              {fabrics.map((f) => (
                <div key={f.id} className="flex items-center justify-between gap-3 px-4 py-3">
                  <div>
                    <div className="text-sm font-medium">
                      {f.quality} · {f.color}
                    </div>
                    {f.reed_pick && (
                      <div className="text-xs text-muted-foreground">Reed / pick {f.reed_pick}</div>
                    )}
                  </div>
                  <div className="text-right">
                    <div className="font-semibold tabular-nums">{formatMeters(f.meters)} m</div>
                    <div className="text-xs text-muted-foreground">
                      {f.rolls} roll{f.rolls === 1 ? "" : "s"}
                    </div>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </section>

        <section>
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-lg font-semibold">Yarn</h2>
            <Link href="/inventory/yarn" className="text-sm text-primary hover:underline">
              Open yarn
            </Link>
          </div>
          <Card>
            <CardContent className="divide-y p-0">
              {yarn.isLoading && <p className="p-4 text-sm text-muted-foreground">Loading…</p>}
              {yarn.data && yarns.length === 0 && (
                <p className="p-4 text-sm text-muted-foreground">No yarn yet.</p>
              )}
              {yarns.map((y) => (
                <div key={y.id} className="flex items-center justify-between gap-3 px-4 py-3">
                  <div>
                    <div className="text-sm font-medium">
                      {[y.name, y.count].filter(Boolean).join(" ")}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {[y.color, y.company].filter(Boolean).join(" · ") || "—"}
                    </div>
                  </div>
                  <div className="text-right font-semibold tabular-nums">
                    {bags(y.qty)}{" "}
                    <span className="text-sm font-normal text-muted-foreground">{unitName(y)}</span>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </section>
      </div>

      {low.data && low.data.rows.length > 0 && (
        <div>
          <h2 className="mb-2 text-lg font-semibold">Low-stock alerts</h2>
          <ReportTable data={low.data} />
        </div>
      )}
    </div>
  );
}
