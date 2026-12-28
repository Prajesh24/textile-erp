"use client";

import type { ColumnDef } from "@tanstack/react-table";
import { ListPage } from "@/components/list-page";
import { Badge } from "@/components/ui/badge";
import { formatAmount } from "@/lib/format";
import { dateCol } from "@/lib/columns";
import type { Row } from "@/lib/query";

const qty = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });
const num = (v: unknown) => (Number(v) ? qty.format(Number(v)) : "");

const TYPES = [
  "OPENING",
  "PURCHASE_RECEIPT",
  "PRODUCTION_IN",
  "MATERIAL_ISSUE",
  "SALE_OUT",
  "SALES_RETURN",
  "PURCHASE_RETURN",
  "TRANSFER_IN",
  "TRANSFER_OUT",
  "ADJUSTMENT",
  "DAMAGE",
].map((t) => ({ value: t, label: t.replace(/_/g, " ").toLowerCase() }));

const columns: ColumnDef<Row>[] = [
  dateCol("date", "Date", { sort: true }),
  {
    id: "movement_type",
    header: "Type",
    enableSorting: true,
    cell: ({ row }) => (
      <span className="inline-flex items-center gap-1.5">
        {String(row.original.movement_type).replace(/_/g, " ").toLowerCase()}
        {Boolean(row.original.is_reversal) && <Badge variant="warning">reversal</Badge>}
      </span>
    ),
  },
  { id: "item_name", header: "Item", accessorKey: "item_name", enableSorting: false },
  {
    id: "roll_no",
    header: "Roll",
    cell: ({ row }) => String(row.original.roll_no ?? ""),
    enableSorting: false,
  },
  {
    id: "warehouse_code",
    header: "Warehouse",
    accessorKey: "warehouse_code",
    enableSorting: false,
  },
  {
    id: "qty_in",
    header: "In",
    meta: { align: "right" },
    cell: ({ row }) => num(row.original.qty_in),
    enableSorting: false,
  },
  {
    id: "qty_out",
    header: "Out",
    meta: { align: "right" },
    cell: ({ row }) => num(row.original.qty_out),
    enableSorting: false,
  },
  {
    id: "rate",
    header: "Rate",
    meta: { align: "right" },
    cell: ({ row }) => formatAmount(String(row.original.rate)),
    enableSorting: false,
  },
  {
    id: "value",
    header: "Value",
    meta: { align: "right" },
    cell: ({ row }) => formatAmount(String(row.original.value)),
    enableSorting: false,
  },
  { id: "ref_no", header: "Reference", accessorKey: "ref_no", enableSorting: false },
];

export default function MovementsPage() {
  return (
    <ListPage
      title="Stock ledger"
      description="Immutable record of every stock change. Corrections appear as reversal rows, never edits."
      endpoint="inventory/movements"
      columns={columns}
      searchHint="Search reference or roll…"
      filters={[
        { name: "movement_type", label: "Types", type: "select", options: TYPES },
        {
          name: "warehouse",
          label: "Warehouses",
          type: "select",
          optionsFrom: { endpoint: "masters/warehouses" },
        },
        {
          name: "raw_material",
          label: "Raw materials",
          type: "select",
          optionsFrom: { endpoint: "masters/raw-materials" },
        },
        {
          name: "variant",
          label: "Fabric variants",
          type: "select",
          optionsFrom: { endpoint: "masters/variants" },
        },
        { name: "date_from", label: "From", type: "date" },
        { name: "date_to", label: "To", type: "date" },
      ]}
    />
  );
}
