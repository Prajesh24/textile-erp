"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { formatMeters } from "@/lib/format";
import { useOptions } from "@/lib/query";
import { cn } from "@/lib/utils";

interface BoardLoom {
  id: number;
  code: string;
  name: string;
  status: "running" | "idle" | "maintenance" | "breakdown";
  fabric_type: string | null;
  quality_id: number | null;
  color_id: number | null;
  color: string | null;
  meters_today: number | string;
  shifts_today: number;
}
interface Board {
  date: string;
  total_meters_today: number | string;
  looms: BoardLoom[];
}

const STATUS_STYLE: Record<BoardLoom["status"], string> = {
  running: "border-green-300 bg-green-50",
  idle: "border-slate-300 bg-slate-50",
  maintenance: "border-amber-300 bg-amber-50",
  breakdown: "border-red-300 bg-red-50",
};
const DOT: Record<BoardLoom["status"], string> = {
  running: "bg-green-500",
  idle: "bg-slate-400",
  maintenance: "bg-amber-500",
  breakdown: "bg-red-500",
};

export default function LoomBoardPage() {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ["loom-board"],
    queryFn: () => api<Board>("production/loom-board/"),
    refetchInterval: 60_000,
  });

  const qualities = useOptions("masters/qualities");
  const colors = useOptions("masters/colors");
  const setStatus = useMutation({
    mutationFn: ({ id, ...body }: { id: number } & Record<string, string | number | null>) =>
      api(`masters/looms/${id}/`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: () => {
      toast.success("Loom updated");
      qc.invalidateQueries({ queryKey: ["loom-board"] });
    },
    onError: (e) => toast.error(e.message),
  });

  const counts = (data?.looms ?? []).reduce<Record<string, number>>((a, l) => {
    a[l.status] = (a[l.status] ?? 0) + 1;
    return a;
  }, {});

  return (
    <div className="space-y-5">
      <PageHeader
        title="Loom board"
        description="Live status of every loom and today's confirmed output."
      />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Today&apos;s production (m)</CardDescription>
            <CardTitle className="text-2xl tabular-nums">
              {data ? formatMeters(data.total_meters_today) : "…"}
            </CardTitle>
          </CardHeader>
        </Card>
        {(["running", "idle", "maintenance", "breakdown"] as const).map((s) => (
          <Card key={s}>
            <CardHeader className="pb-2">
              <CardDescription className="capitalize">{s}</CardDescription>
              <CardTitle className="text-2xl tabular-nums">
                {data ? (counts[s] ?? 0) : "…"}
              </CardTitle>
            </CardHeader>
          </Card>
        ))}
      </div>
      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5">
        {data?.looms.map((l) => (
          <Card key={l.id} className={cn("border-2", STATUS_STYLE[l.status])}>
            <CardContent className="space-y-2 p-4">
              <div className="flex items-center justify-between">
                <span className="font-semibold">{l.code}</span>
                <span className={cn("h-2.5 w-2.5 rounded-full", DOT[l.status])} aria-hidden />
              </div>
              <Select
                aria-label={`Fabric type on ${l.code}`}
                className="h-8 bg-white text-xs"
                value={l.quality_id ? String(l.quality_id) : ""}
                disabled={setStatus.isPending}
                onChange={(e) =>
                  setStatus.mutate({
                    id: l.id,
                    current_quality: e.target.value ? Number(e.target.value) : null,
                  })
                }
              >
                <option value="">Fabric type: not set</option>
                {qualities.options.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </Select>
              <Select
                aria-label={`Color on ${l.code}`}
                className="h-8 bg-white text-xs"
                value={l.color_id ? String(l.color_id) : ""}
                disabled={setStatus.isPending}
                onChange={(e) =>
                  setStatus.mutate({
                    id: l.id,
                    current_color: e.target.value ? Number(e.target.value) : null,
                  })
                }
              >
                <option value="">Color: not set</option>
                {colors.options.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </Select>
              <div className="text-2xl font-semibold tabular-nums">
                {formatMeters(l.meters_today)}
                <span className="ml-1 text-xs font-normal text-muted-foreground">m today</span>
              </div>
              <div className="text-xs text-muted-foreground">
                {l.shifts_today} shift{l.shifts_today === 1 ? "" : "s"} confirmed
              </div>
              <Select
                aria-label={`Status of ${l.code}`}
                className="h-8 bg-white text-xs"
                value={l.status}
                disabled={setStatus.isPending}
                onChange={(e) => setStatus.mutate({ id: l.id, status: e.target.value })}
              >
                <option value="running">Running</option>
                <option value="idle">Idle</option>
                <option value="maintenance">Maintenance</option>
                <option value="breakdown">Breakdown</option>
              </Select>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
