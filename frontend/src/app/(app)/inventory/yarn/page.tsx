"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { AddYarnDialog } from "@/components/yarn-create-dialog";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/format";

interface Yarn {
  id: number;
  name: string;
  count: string;
  color: string;
  company: string;
  unit: string;
  qty: number | string;
  avg_cost?: number | null;
}

const bags = (v: number | string) => {
  const n = Number(v);
  return Number.isInteger(n) ? String(n) : formatAmount(n);
};
const unitLabel = (y: Yarn) => (y.unit === "bag" ? (Number(y.qty) === 1 ? "bag" : "bags") : y.unit);
const positive = (v: string) => v.trim() !== "" && Number(v) > 0;

function useRefresh() {
  const qc = useQueryClient();
  return () => {
    for (const k of ["yarn-stock", "report", "list", "options"])
      qc.invalidateQueries({ queryKey: [k] });
  };
}

/** Inside a yarn's card: add or subtract bags. */
function YarnDialog({ yarn, onClose }: { yarn: Yarn | null; onClose: () => void }) {
  const refresh = useRefresh();
  const [addQty, setAddQty] = useState("");
  const [rate, setRate] = useState("");
  const [subQty, setSubQty] = useState("");
  const [note, setNote] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const run = useMutation({
    mutationFn: ({ kind, body }: { kind: "add" | "subtract"; body: Record<string, unknown> }) =>
      api(`inventory/yarn-stock/${yarn!.id}/${kind}/`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (_r, v) => {
      toast.success(v.kind === "add" ? "Bags added" : "Bags subtracted");
      if (v.kind === "add") {
        setAddQty("");
        setRate("");
      } else {
        setSubQty("");
        setNote("");
      }
      refresh();
    },
    onError: (e) => toast.error(e.message),
  });

  const remove = useMutation({
    mutationFn: () => api(`inventory/yarn-stock/${yarn!.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Yarn deleted");
      refresh();
      setConfirmDelete(false);
      onClose();
    },
    onError: (e) => {
      setConfirmDelete(false);
      toast.error(e.message);
    },
  });

  if (!yarn) return null;
  return (
    <Dialog
      open
      onClose={onClose}
      title={[yarn.name, yarn.count].filter(Boolean).join(" ")}
      description={[yarn.color, yarn.company].filter(Boolean).join(" · ")}
    >
      <div className="space-y-5">
        <div className="text-3xl font-semibold tabular-nums">
          {bags(yarn.qty)}
          <span className="ml-1 text-sm font-normal text-muted-foreground">
            {unitLabel(yarn)} in stock
          </span>
        </div>
        {yarn.avg_cost != null && Number(yarn.qty) > 0 && (
          <p className="-mt-3 text-xs text-muted-foreground">
            Real cost NPR {formatAmount(yarn.avg_cost)} per{" "}
            {yarn.unit === "bag" ? "bag" : yarn.unit}, including transport and border tax.
          </p>
        )}

        <div className="space-y-3 rounded-md border p-3">
          <h3 className="text-sm font-semibold">Add {yarn.unit === "bag" ? "bags" : yarn.unit}</h3>
          <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
            <Input
              aria-label="Bags to add"
              placeholder="Bags"
              inputMode="decimal"
              value={addQty}
              onChange={(e) => setAddQty(e.target.value)}
            />
            <Input
              aria-label="Rate per bag (optional)"
              placeholder={`Rate / ${yarn.unit} (optional)`}
              inputMode="decimal"
              value={rate}
              onChange={(e) => setRate(e.target.value)}
            />
            <Button
              type="button"
              disabled={!positive(addQty) || run.isPending}
              onClick={() =>
                run.mutate({ kind: "add", body: { qty: addQty, ...(rate ? { rate } : {}) } })
              }
            >
              Add
            </Button>
          </div>
        </div>

        <div className="space-y-3 rounded-md border p-3">
          <h3 className="text-sm font-semibold">
            Subtract {yarn.unit === "bag" ? "bags" : yarn.unit}
          </h3>
          <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
            <Input
              aria-label="Bags to subtract"
              placeholder="Bags"
              inputMode="decimal"
              value={subQty}
              onChange={(e) => setSubQty(e.target.value)}
            />
            <Input
              aria-label="Reason (optional)"
              placeholder="Reason (optional)"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            <Button
              type="button"
              variant="outline"
              disabled={!positive(subQty) || run.isPending}
              onClick={() => run.mutate({ kind: "subtract", body: { qty: subQty, note } })}
            >
              Subtract
            </Button>
          </div>
        </div>

        <div className="flex justify-end border-t pt-3">
          <Button
            type="button"
            variant="outline"
            className="text-destructive"
            onClick={() => setConfirmDelete(true)}
          >
            <Trash2 className="h-4 w-4" /> Delete this yarn
          </Button>
        </div>
      </div>
      <ConfirmDialog
        open={confirmDelete}
        title="Delete this yarn?"
        message={`${[yarn.name, yarn.count, yarn.color, yarn.company].filter(Boolean).join(" · ")} will be removed from this page. This only works when no stock is left (subtract it first). Past records keep their history.`}
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          await remove.mutateAsync().catch(() => undefined);
        }}
        onClose={() => setConfirmDelete(false)}
      />
    </Dialog>
  );
}

export default function YarnPage() {
  const [adding, setAdding] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: ["yarn-stock"],
    queryFn: () => api<Yarn[]>("inventory/yarn-stock/"),
  });
  const [search, setSearch] = useState("");
  const open = data?.find((y) => y.id === openId) ?? null;
  const term = search.trim().toLowerCase();
  const shown = (data ?? []).filter(
    (y) => !term || [y.name, y.count, y.color, y.company].join(" ").toLowerCase().includes(term),
  );
  const total = shown.filter((y) => y.unit === "bag").reduce((s, y) => s + Number(y.qty), 0);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Yarn"
        description="One card for each yarn. Open a card to add or subtract bags."
        actions={
          <Button onClick={() => setAdding(true)}>
            <Plus className="h-4 w-4" /> Add yarn
          </Button>
        }
      />
      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {data && data.length > 0 && (
        <Input
          type="search"
          aria-label="Search yarn"
          placeholder="Search yarn quality, count, color or company…"
          className="max-w-sm"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      )}
      {data && data.length > 0 && shown.length === 0 && (
        <p className="text-sm text-muted-foreground">No yarn matches “{search}”.</p>
      )}
      {data && (
        <p className="text-sm text-muted-foreground">
          {shown.length} yarn{shown.length === 1 ? "" : "s"} · {bags(total)} bags in stock
          {data.some((y) => y.unit !== "bag")
            ? " (yarns counted in other units are not included)"
            : ""}
        </p>
      )}
      {data && data.length === 0 && (
        <Card>
          <CardContent className="p-6 text-sm text-muted-foreground">
            No yarn yet. Click <b>Add yarn</b> to create your first one.
          </CardContent>
        </Card>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {shown.map((y) => (
          <button
            key={y.id}
            type="button"
            onClick={() => setOpenId(y.id)}
            className="text-left"
            aria-label={[y.name, y.count, y.color, y.company].filter(Boolean).join(" ")}
          >
            <Card className="h-full transition hover:border-primary hover:shadow-md">
              <CardHeader className="pb-2">
                <CardDescription>{y.company || "No company"}</CardDescription>
                <CardTitle className="text-lg">
                  {[y.name, y.count].filter(Boolean).join(" ")}
                </CardTitle>
                <p className="text-sm text-muted-foreground">{y.color || "No color"}</p>
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-semibold tabular-nums">
                  {bags(y.qty)}
                  <span className="ml-1 text-sm font-normal text-muted-foreground">
                    {unitLabel(y)}
                  </span>
                </div>
              </CardContent>
            </Card>
          </button>
        ))}
      </div>
      <AddYarnDialog open={adding} onClose={() => setAdding(false)} />
      <YarnDialog yarn={open} onClose={() => setOpenId(null)} />
    </div>
  );
}
