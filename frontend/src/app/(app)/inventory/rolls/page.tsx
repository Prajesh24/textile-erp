"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { FormField } from "@/components/form-field";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { formatMeters } from "@/lib/format";
import { useOptions } from "@/lib/query";

interface Fabric {
  id: number;
  quality: string;
  color: string;
  reed_pick: string;
  rolls: number;
  meters: number | string;
  looms: { loom: string; meters: number | string }[];
  recipe?: { yarn: string; bags_per_100m: string }[];
}

const NEW = "__new__";
const rand = () => Math.random().toString(36).slice(2, 7).toUpperCase();

function useRefresh() {
  const qc = useQueryClient();
  return () => {
    for (const k of ["fabric-stock", "report", "list", "options"])
      qc.invalidateQueries({ queryKey: [k] });
  };
}

/** Create a new fabric: pick (or type) the fabric type and the color. */
function AddFabricDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const refresh = useRefresh();
  const qualities = useOptions("masters/qualities");
  const colors = useOptions("masters/colors");
  const [quality, setQuality] = useState("");
  const [newQuality, setNewQuality] = useState("");
  const [reedPick, setReedPick] = useState("");
  const [color, setColor] = useState("");
  const [newColor, setNewColor] = useState("");

  const ready =
    (quality === NEW ? newQuality.trim() : quality) && (color === NEW ? newColor.trim() : color);

  const create = useMutation({
    mutationFn: async () => {
      let q = quality;
      if (quality === NEW) {
        const r = await api<{ id: number }>("masters/qualities/", {
          method: "POST",
          body: JSON.stringify({
            code: `Q-${rand()}`,
            name: newQuality.trim(),
            reed_pick: reedPick.trim(),
          }),
        });
        q = String(r.id);
      }
      let c = color;
      if (color === NEW) {
        const r = await api<{ id: number }>("masters/colors/", {
          method: "POST",
          body: JSON.stringify({ code: `C-${rand()}`, name: newColor.trim() }),
        });
        c = String(r.id);
      }
      return api("inventory/fabric-stock/", {
        method: "POST",
        body: JSON.stringify({ quality: Number(q), color: Number(c) }),
      });
    },
    onSuccess: () => {
      toast.success("Fabric added");
      setQuality("");
      setNewQuality("");
      setReedPick("");
      setColor("");
      setNewColor("");
      refresh();
      onClose();
    },
    onError: (e) =>
      toast.error(
        /unique|already exists/i.test(e.message) ? "That fabric already exists." : e.message,
      ),
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Add fabric"
      description="Create a new fabric (type and color). It gets its own card, where you can add stock."
    >
      <div className="space-y-4">
        <FormField label="Fabric type *" htmlFor="af-quality">
          <Select id="af-quality" value={quality} onChange={(e) => setQuality(e.target.value)}>
            <option value="">Select…</option>
            {qualities.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
            <option value={NEW}>+ New fabric type…</option>
          </Select>
        </FormField>
        {quality === NEW && (
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField label="New fabric type name *" htmlFor="af-newq">
              <Input
                id="af-newq"
                value={newQuality}
                onChange={(e) => setNewQuality(e.target.value)}
              />
            </FormField>
            <FormField label="Reed / pick" htmlFor="af-reed">
              <Input
                id="af-reed"
                placeholder="e.g. 60x60"
                value={reedPick}
                onChange={(e) => setReedPick(e.target.value)}
              />
            </FormField>
          </div>
        )}
        <FormField label="Color *" htmlFor="af-color">
          <Select id="af-color" value={color} onChange={(e) => setColor(e.target.value)}>
            <option value="">Select…</option>
            {colors.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
            <option value={NEW}>+ New color…</option>
          </Select>
        </FormField>
        {color === NEW && (
          <FormField label="New color name *" htmlFor="af-newc">
            <Input id="af-newc" value={newColor} onChange={(e) => setNewColor(e.target.value)} />
          </FormField>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="button"
            disabled={!ready || create.isPending}
            onClick={() => create.mutate()}
          >
            {create.isPending ? "Adding…" : "Add fabric"}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

interface RollRow {
  id: number;
  roll_no: string;
  loom_code: string | null;
  length_m: string;
  produced_date: string;
}

/** Inside a fabric's card: add rolls, or take meters out of chosen rolls. */
function FabricDialog({ fabric, onClose }: { fabric: Fabric | null; onClose: () => void }) {
  const refresh = useRefresh();
  const looms = useOptions("masters/looms", (r) => String(r.name || r.code));
  const [loom, setLoom] = useState("");
  const [newRolls, setNewRolls] = useState<string[]>([""]);
  const [take, setTake] = useState<Record<number, string>>({}); // roll id -> meters to take
  const [note, setNote] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [useYarn, setUseYarn] = useState(true);

  const rolls = useQuery({
    queryKey: ["fabric-rolls", fabric?.id, fabric?.rolls, fabric?.meters],
    queryFn: () =>
      api<{ results: RollRow[] }>(
        `inventory/rolls/?variant=${fabric!.id}&status=in_stock&page_size=200&ordering=produced_date`,
      ),
    enabled: !!fabric,
  });

  const run = useMutation({
    mutationFn: ({ kind, body }: { kind: "add" | "subtract"; body: Record<string, unknown> }) =>
      api(`inventory/fabric-stock/${fabric!.id}/${kind}/`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (r, v) => {
      const used = (r as { yarn_used?: { yarn: string; bags: string }[] }).yarn_used ?? [];
      toast.success(
        v.kind === "add"
          ? `Rolls added${used.length ? `. Yarn used: ${used.map((u) => `${Number(u.bags)} bags of ${u.yarn}`).join(", ")}` : ""}`
          : "Quantity subtracted",
        { duration: used.length ? 8000 : 4000 },
      );
      if (v.kind === "add") setNewRolls([""]);
      else {
        setTake({});
        setNote("");
      }
      refresh();
    },
    onError: (e) => toast.error(e.message),
  });

  const remove = useMutation({
    mutationFn: () => api(`inventory/fabric-stock/${fabric!.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Fabric deleted");
      refresh();
      setConfirmDelete(false);
      onClose();
    },
    onError: (e) => {
      setConfirmDelete(false);
      toast.error(e.message);
    },
  });

  if (!fabric) return null;
  const pos = (v: string) => v.trim() !== "" && Number(v) > 0;
  const filled = newRolls.filter((x) => x.trim() !== "");
  const addOk = filled.length > 0 && filled.every(pos) && !!loom;
  const addTotal = filled.reduce((a, b) => a + (Number(b) || 0), 0);
  const picked = Object.entries(take);
  const rollById = new Map((rolls.data?.results ?? []).map((r) => [r.id, r]));
  const subOk =
    picked.length > 0 &&
    picked.every(
      ([id, m]) => pos(m) && Number(m) <= Number(rollById.get(Number(id))?.length_m ?? 0),
    );
  const subTotal = picked.reduce((a, [, m]) => a + (Number(m) || 0), 0);

  return (
    <Dialog
      open
      onClose={onClose}
      wide
      title={`${fabric.quality} · ${fabric.color}`}
      description={fabric.reed_pick ? `Reed / pick ${fabric.reed_pick}` : undefined}
    >
      <div className="space-y-5">
        <div>
          <div className="text-3xl font-semibold tabular-nums">
            {formatMeters(fabric.meters)}
            <span className="ml-1 text-sm font-normal text-muted-foreground">m in stock</span>
          </div>
          <p className="text-sm text-muted-foreground">
            {fabric.rolls} roll{fabric.rolls === 1 ? "" : "s"}
          </p>
          {fabric.looms.length > 0 && (
            <ul className="mt-2 space-y-0.5 text-sm">
              {fabric.looms.map((l) => (
                <li key={l.loom} className="flex justify-between">
                  <span>{l.loom}</span>
                  <span className="tabular-nums text-muted-foreground">
                    {formatMeters(l.meters)} m
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-3 rounded-md border p-3">
            <h3 className="text-sm font-semibold">Add rolls</h3>
            <Select aria-label="Loom" value={loom} onChange={(e) => setLoom(e.target.value)}>
              <option value="">Loom…</option>
              {looms.options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
            <div className="space-y-2">
              {newRolls.map((m, i) => (
                <div key={i} className="flex items-center gap-2">
                  <span className="w-14 text-xs text-muted-foreground">Roll {i + 1}</span>
                  <Input
                    aria-label={`Meters of roll ${i + 1}`}
                    placeholder="Meters"
                    inputMode="decimal"
                    value={m}
                    onChange={(e) =>
                      setNewRolls(newRolls.map((x, k) => (k === i ? e.target.value : x)))
                    }
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label="Remove roll"
                    disabled={newRolls.length === 1}
                    onClick={() => setNewRolls(newRolls.filter((_, k) => k !== i))}
                  >
                    <X className="h-4 w-4" />
                  </Button>
                </div>
              ))}
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setNewRolls([...newRolls, ""])}
              >
                <Plus className="h-4 w-4" /> Another roll
              </Button>
            </div>
            {!!fabric.recipe?.length && (
              <label className="flex items-start gap-2 rounded-md bg-muted/50 p-2 text-xs">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={useYarn}
                  onChange={(e) => setUseYarn(e.target.checked)}
                />
                <span>
                  <b>Use yarn from stock</b> —{" "}
                  {fabric.recipe
                    .map((x) => `${Number(x.bags_per_100m)} bags of ${x.yarn} per 100 m`)
                    .join(" + ")}
                  {addTotal > 0 && useYarn
                    ? `. These rolls use ${fabric.recipe
                        .map((x) => `${Math.round(addTotal * Number(x.bags_per_100m)) / 100} bags`)
                        .join(" + ")}.`
                    : ""}
                </span>
              </label>
            )}
            <Button
              type="button"
              disabled={!addOk || run.isPending}
              onClick={() =>
                run.mutate({
                  kind: "add",
                  body: { rolls: filled, loom: Number(loom), use_yarn: useYarn },
                })
              }
            >
              Add {filled.length || ""} roll{filled.length === 1 ? "" : "s"}
              {addTotal ? ` (${formatMeters(addTotal)} m)` : ""}
            </Button>
          </div>

          <div className="space-y-3 rounded-md border p-3">
            <h3 className="text-sm font-semibold">Subtract</h3>
            <p className="text-xs text-muted-foreground">
              Tick the rolls to take from. Take the full length to remove the roll, or fewer meters
              to keep the rest as a smaller roll.
            </p>
            <div className="max-h-56 space-y-1 overflow-y-auto">
              {rolls.data?.results.length === 0 && (
                <p className="text-sm text-muted-foreground">No rolls in stock.</p>
              )}
              {rolls.data?.results.map((r) => {
                const on = r.id in take;
                return (
                  <div key={r.id} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      aria-label={`Select ${r.roll_no}`}
                      checked={on}
                      onChange={(e) => {
                        const next = { ...take };
                        if (e.target.checked) next[r.id] = String(r.length_m);
                        else delete next[r.id];
                        setTake(next);
                      }}
                    />
                    <span className="flex-1">
                      {r.roll_no}
                      <span className="text-muted-foreground">
                        {" "}
                        · {r.loom_code ?? "no loom"} · {formatMeters(r.length_m)} m
                      </span>
                    </span>
                    {on && (
                      <Input
                        aria-label={`Meters to take from ${r.roll_no}`}
                        className="h-8 w-24"
                        inputMode="decimal"
                        value={take[r.id]}
                        onChange={(e) => setTake({ ...take, [r.id]: e.target.value })}
                      />
                    )}
                  </div>
                );
              })}
            </div>
            <Input
              aria-label="Reason (optional)"
              placeholder="Reason (optional)"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            <Button
              type="button"
              variant="outline"
              disabled={!subOk || run.isPending}
              onClick={() =>
                run.mutate({
                  kind: "subtract",
                  body: {
                    rolls: picked.map(([id, m]) => ({ roll: Number(id), meters: m })),
                    note,
                  },
                })
              }
            >
              Subtract {picked.length || ""} roll{picked.length === 1 ? "" : "s"}
              {subTotal ? ` (${formatMeters(subTotal)} m)` : ""}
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
            <Trash2 className="h-4 w-4" /> Delete this fabric
          </Button>
        </div>
      </div>
      <ConfirmDialog
        open={confirmDelete}
        title="Delete this fabric?"
        message={`${fabric.quality} · ${fabric.color} will be removed from this page. This only works when no stock is left (subtract it first). Past records keep their history.`}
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

export default function FabricInStockPage() {
  const [adding, setAdding] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: ["fabric-stock"],
    queryFn: () => api<Fabric[]>("inventory/fabric-stock/"),
  });
  const [search, setSearch] = useState("");
  const open = data?.find((f) => f.id === openId) ?? null;
  const term = search.trim().toLowerCase();
  const shown = (data ?? []).filter(
    (f) => !term || [f.quality, f.color, f.reed_pick].join(" ").toLowerCase().includes(term),
  );
  const totalM = shown.reduce((s, f) => s + Number(f.meters), 0);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Fabric in stock"
        description="One card for each fabric. Open a card to add or subtract meters."
        actions={
          <Button onClick={() => setAdding(true)}>
            <Plus className="h-4 w-4" /> Add fabric
          </Button>
        }
      />
      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {data && data.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Input
            type="search"
            aria-label="Search fabric"
            placeholder="Search fabric type, color or reed / pick…"
            className="max-w-sm"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <p className="text-sm text-muted-foreground">
            {shown.length} fabric{shown.length === 1 ? "" : "s"} · {formatMeters(totalM)} m in stock
          </p>
        </div>
      )}
      {data && data.length > 0 && shown.length === 0 && (
        <p className="text-sm text-muted-foreground">No fabric matches “{search}”.</p>
      )}
      {data && data.length === 0 && (
        <Card>
          <CardContent className="p-6 text-sm text-muted-foreground">
            No fabric yet. Click <b>Add fabric</b> to create your first one.
          </CardContent>
        </Card>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {shown.map((f) => (
          <button
            key={f.id}
            type="button"
            onClick={() => setOpenId(f.id)}
            className="text-left"
            aria-label={`${f.quality} ${f.color}`}
          >
            <Card className="h-full transition hover:border-primary hover:shadow-md">
              <CardHeader className="pb-2">
                <CardDescription>{f.quality}</CardDescription>
                <CardTitle className="text-lg">{f.color}</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-semibold tabular-nums">
                  {formatMeters(f.meters)}
                  <span className="ml-1 text-sm font-normal text-muted-foreground">m</span>
                </div>
                <p className="text-xs text-muted-foreground">
                  {f.rolls} roll{f.rolls === 1 ? "" : "s"}
                  {f.reed_pick ? ` · ${f.reed_pick}` : ""}
                </p>
              </CardContent>
            </Card>
          </button>
        ))}
      </div>
      <AddFabricDialog open={adding} onClose={() => setAdding(false)} />
      <FabricDialog fabric={open} onClose={() => setOpenId(null)} />
    </div>
  );
}
