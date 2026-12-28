"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PageHeader } from "@/components/page-header";
import type { ReportData } from "@/components/report-table";
import { useUser } from "@/components/session";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { formatMeters } from "@/lib/format";
import { canWrite } from "@/lib/masters-config";
import { useOptions } from "@/lib/query";

interface LoomRow {
  id: number;
  code: string;
  name: string;
  status: string;
  current_quality: number | null;
  current_color: number | null;
}

const STATUS_VARIANT: Record<string, "success" | "muted" | "warning" | "danger"> = {
  running: "success",
  idle: "muted",
  maintenance: "warning",
  breakdown: "danger",
};

export default function InventoryLoomsPage() {
  const qc = useQueryClient();
  const user = useUser();
  const editable = canWrite(user.role, { writeRoles: ["production"] });
  const qualities = useOptions("masters/qualities");
  const colors = useOptions("masters/colors");
  const looms = useQuery({
    queryKey: ["looms", "inventory"],
    queryFn: () =>
      api<{ results: LoomRow[] }>("masters/looms/?page_size=100&is_active=true&ordering=code"),
  });
  const stock = useQuery({
    queryKey: ["report", "stock-by-loom"],
    queryFn: () => api<ReportData>("reports/stock-by-loom/"),
  });

  const meters: Record<string, number> = {};
  for (const r of stock.data?.rows ?? []) {
    if (r._style) continue;
    const k = String(r.loom);
    meters[k] = (meters[k] ?? 0) + Number(r.meters);
  }

  const save = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Record<string, number | null> }) =>
      api(`masters/looms/${id}/`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: () => {
      toast.success("Loom updated");
      qc.invalidateQueries({ queryKey: ["looms"] });
      qc.invalidateQueries({ queryKey: ["loom-board"] });
    },
    onError: (e) => toast.error(e.message),
  });

  const opts = (list: { value: string; label: string }[]) =>
    list.map((o) => (
      <option key={o.value} value={o.value}>
        {o.label}
      </option>
    ));
  const set = (id: number, field: "current_quality" | "current_color", v: string) =>
    save.mutate({ id, body: { [field]: v ? Number(v) : null } });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Looms"
        description={
          editable
            ? "Which fabric type and color each loom is running, and the fabric in stock from it. Change the dropdowns to update a loom."
            : "Which fabric type and color each loom is running, and the fabric in stock from it."
        }
      />
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/50 text-left text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-3 py-2">Loom</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Fabric type</th>
              <th className="px-3 py-2">Color</th>
              <th className="px-3 py-2 text-right">In stock (m)</th>
            </tr>
          </thead>
          <tbody>
            {looms.data?.results.map((l) => (
              <tr key={l.id} className="border-b last:border-0">
                <td className="px-3 py-2 font-medium">{l.name || l.code}</td>
                <td className="px-3 py-2">
                  <Badge variant={STATUS_VARIANT[l.status] ?? "muted"}>{l.status}</Badge>
                </td>
                <td className="px-3 py-2">
                  <Select
                    aria-label={`Fabric type on ${l.code}`}
                    className="h-8 min-w-40"
                    value={l.current_quality ? String(l.current_quality) : ""}
                    disabled={!editable || save.isPending}
                    onChange={(e) => set(l.id, "current_quality", e.target.value)}
                  >
                    <option value="">— not set —</option>
                    {opts(qualities.options)}
                  </Select>
                </td>
                <td className="px-3 py-2">
                  <Select
                    aria-label={`Color on ${l.code}`}
                    className="h-8 min-w-36"
                    value={l.current_color ? String(l.current_color) : ""}
                    disabled={!editable || save.isPending}
                    onChange={(e) => set(l.id, "current_color", e.target.value)}
                  >
                    <option value="">— not set —</option>
                    {opts(colors.options)}
                  </Select>
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {formatMeters(meters[l.code] ?? 0)}
                </td>
              </tr>
            ))}
            {looms.isLoading && (
              <tr>
                <td className="px-3 py-4 text-muted-foreground" colSpan={5}>
                  Loading…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
