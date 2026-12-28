"use client";

import type { ColumnDef } from "@tanstack/react-table";
import { Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { DocDetail, StatusBadge, type DocAction } from "@/components/doc-detail";
import { ListPage } from "@/components/list-page";
import { ProductionEntryForm } from "@/components/production-entry-form";
import { useUser } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { formatAmount, formatKg, formatMeters } from "@/lib/format";
import { dateCol } from "@/lib/columns";
import type { Row } from "@/lib/query";

const dash = (v: unknown, f: (x: string) => string = String) =>
  v === null || v === undefined || v === "" ? "—" : f(String(v));

function EntryBody({ doc, showCost }: { doc: Row; showCost: boolean }) {
  const yarn = (doc.yarn_lines as Row[]) ?? [];
  const rolls = (doc.roll_lines as Row[]) ?? [];
  const numbers = (doc.roll_numbers as string[]) ?? [];
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div>
        <h3 className="mb-1 text-sm font-semibold">Yarn consumed</h3>
        <table className="w-full text-sm">
          <tbody>
            {yarn.map((l) => (
              <tr key={String(l.id)} className="border-b last:border-0">
                <td className="py-1.5 pr-2">{String(l.raw_material_name)}</td>
                <td className="py-1.5 pr-2 text-muted-foreground">{String(l.warehouse_code)}</td>
                <td className="py-1.5 text-right tabular-nums">{formatKg(String(l.qty_kg))} kg</td>
              </tr>
            ))}
          </tbody>
        </table>
        {showCost && Boolean(doc.yarn_cost) && (
          <p className="mt-2 text-sm text-muted-foreground">
            Yarn cost NPR {formatAmount(String(doc.yarn_cost))} = NPR{" "}
            {formatAmount(String(doc.cost_per_m))} per meter
          </p>
        )}
      </div>
      <div>
        <h3 className="mb-1 text-sm font-semibold">Rolls produced</h3>
        <table className="w-full text-sm">
          <tbody>
            {rolls.map((l, i) => (
              <tr key={String(l.id)} className="border-b last:border-0">
                <td className="py-1.5 pr-2">{numbers[i] ?? `Roll ${i + 1}`}</td>
                <td className="py-1.5 pr-2 text-muted-foreground">Grade {String(l.grade)}</td>
                <td className="py-1.5 text-right tabular-nums">
                  {formatMeters(String(l.length_m))} m
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function ProductionEntriesPage() {
  const user = useUser();
  const showCost = user.role !== "production"; // the API omits cost fields for Production staff anyway
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Row | null>(null);
  const [selected, setSelected] = useState<Row | null>(null);

  const columns = useMemo<ColumnDef<Row>[]>(
    () => [
      {
        id: "number",
        header: "Entry",
        enableSorting: true,
        cell: ({ row }) => (
          <button
            className="font-medium text-primary hover:underline"
            onClick={() => setSelected(row.original)}
          >
            {String(row.original.number)}
          </button>
        ),
      },
      dateCol("date", "Date", { sort: true }),
      {
        id: "shift",
        header: "Shift",
        cell: ({ row }) => String(row.original.shift),
        enableSorting: false,
      },
      { id: "loom_code", header: "Loom", accessorKey: "loom_code", enableSorting: false },
      { id: "variant_sku", header: "Fabric", accessorKey: "variant_sku", enableSorting: false },
      {
        id: "meters_produced",
        header: "Meters",
        meta: { align: "right" },
        cell: ({ row }) => formatMeters(String(row.original.meters_produced)),
        enableSorting: true,
      },
      {
        id: "efficiency_pct",
        header: "Eff. %",
        meta: { align: "right" },
        cell: ({ row }) => dash(row.original.efficiency_pct),
        enableSorting: false,
      },
      {
        id: "downtime_minutes",
        header: "Down (min)",
        meta: { align: "right" },
        cell: ({ row }) => String(row.original.downtime_minutes),
        enableSorting: false,
      },
      {
        id: "status",
        header: "Status",
        cell: ({ row }) => <StatusBadge status={String(row.original.status)} />,
        enableSorting: false,
      },
    ],
    [],
  );

  function actionsFor(doc: Row): DocAction[] {
    if (doc.status === "draft")
      return [
        {
          key: "confirm",
          label: "Confirm",
          confirm:
            "Confirming issues the yarn from stock and creates the fabric rolls with their cost. It cannot be edited afterwards.",
        },
        {
          key: "cancel",
          label: "Cancel",
          destructive: true,
          confirm: "The draft will be cancelled.",
        },
      ];
    if (doc.status === "confirmed")
      return [
        {
          key: "cancel",
          label: "Cancel (reverse)",
          destructive: true,
          confirm:
            "The yarn goes back to stock and the rolls are voided by reversing entries. Not possible if any roll was sold, moved or written off.",
        },
      ];
    return [];
  }

  const close = () => {
    setCreating(false);
    setEditing(null);
  };

  return (
    <>
      <ListPage
        title="Production entries"
        description="One entry per loom per shift. Confirm to issue yarn and create the rolls."
        endpoint="production/entries"
        columns={columns}
        searchHint="Search entry, loom, fabric…"
        filters={[
          {
            name: "status",
            label: "Statuses",
            type: "select",
            options: ["draft", "confirmed", "cancelled"].map((s) => ({ value: s, label: s })),
          },
          {
            name: "loom",
            label: "Looms",
            type: "select",
            optionsFrom: { endpoint: "masters/looms", label: (r) => String(r.code) },
          },
          {
            name: "shift",
            label: "Shifts",
            type: "select",
            options: [
              { value: "day", label: "Day" },
              { value: "night", label: "Night" },
            ],
          },
          { name: "date_from", label: "From", type: "date" },
          { name: "date_to", label: "To", type: "date" },
        ]}
        actions={
          <Button onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" /> New entry
          </Button>
        }
      />
      <Dialog
        open={creating || editing !== null}
        onClose={close}
        title={editing ? `Edit ${editing.number}` : "New production entry"}
        wide
      >
        {(creating || editing) && (
          <ProductionEntryForm initial={editing ?? undefined} onDone={close} />
        )}
      </Dialog>
      {selected && (
        <DocDetail
          endpoint="production/entries"
          doc={selected}
          onClose={() => setSelected(null)}
          onEdit={
            selected.status === "draft"
              ? () => {
                  setEditing(selected);
                  setSelected(null);
                }
              : undefined
          }
          actions={actionsFor(selected)}
          facts={[
            ["Date", String(selected.date)],
            ["Shift", String(selected.shift)],
            ["Loom", String(selected.loom_code)],
            ["Operator", String(selected.operator_name ?? "")],
            ["Fabric", String(selected.variant_sku)],
            ["Meters", formatMeters(String(selected.meters_produced))],
            ["Efficiency", dash(selected.efficiency_pct, (x) => `${x}%`)],
            [
              "Downtime",
              Number(selected.downtime_minutes)
                ? `${selected.downtime_minutes} min ${selected.downtime_reason ? `(${selected.downtime_reason})` : ""}`
                : "",
            ],
          ]}
          body={<EntryBody doc={selected} showCost={showCost} />}
        />
      )}
    </>
  );
}
