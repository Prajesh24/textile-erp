"use client";

import { DateText } from "@/components/date-mode";
import { type DocFormConfig } from "@/components/doc-form";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { ShipmentPanel } from "@/components/shipment-panel";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { sumLines } from "@/lib/calc";
import { formatAmount } from "@/lib/format";
import { materialLabel } from "@/lib/labels";
import type { Row } from "@/lib/query";

const form: DocFormConfig = {
  endpoint: "purchases/orders",
  singular: "purchase order",
  lineLabel: "item",
  header: [
    {
      name: "supplier",
      label: "Supplier",
      type: "fk",
      required: true,
      fk: {
        endpoint: "masters/suppliers",
        label: (r) => String(r.name),
        create: { singular: "supplier" },
      },
    },
    {
      name: "origin",
      label: "Buying from",
      type: "select",
      required: true,
      defaultValue: "nepal",
      options: [
        { value: "nepal", label: "Nepal (local)" },
        { value: "india", label: "India (import)" },
      ],
    },
    {
      name: "transport_cost",
      label: "Transportation cost (NPR)",
      type: "number",
      step: "0.01",
      showWhen: (v) => v.origin === "india",
      hint: "Freight for this import. No VAT is charged on it.",
    },
    {
      name: "border_tax_rate",
      label: "Border tax (%)",
      type: "number",
      step: "0.01",
      showWhen: (v) => v.origin === "india",
      hint: "Blank = 1 %. Charged on the goods value; VAT is charged on goods + border tax.",
    },
    { name: "date", label: "Order date", type: "date", required: true },
    { name: "expected_date", label: "Expected on", type: "date", blank: "null" },
    { name: "notes", label: "Notes", type: "textarea", full: true },
  ],
  lines: [
    {
      name: "raw_material",
      label: "Raw material",
      type: "fk",
      required: true,
      width: "1fr",
      fk: {
        endpoint: "masters/raw-materials",
        label: materialLabel,
        create: { singular: "yarn", kind: "yarn" },
      },
    },
    { name: "qty", label: "Quantity", type: "number", required: true, width: "8rem" },
    {
      name: "rate",
      label: "Rate / unit",
      type: "number",
      required: true,
      allowZero: true,
      width: "8rem",
    },
    { name: "vat_rate", label: "VAT %", type: "number", width: "6rem", defaultValue: "13" },
    {
      name: "amount",
      label: "Amount",
      type: "number",
      width: "9rem",
      computed: (l) => formatAmount(sumLines([l]).total),
    },
  ],
  totals: (v) => {
    const t = sumLines(v.lines);
    if (v.origin !== "india")
      return [
        ["Taxable", formatAmount(t.taxable)],
        ["VAT", formatAmount(t.vat)],
        ["Total (NPR)", formatAmount(t.total)],
      ];
    // Import from India: border tax on the goods; VAT on goods + border tax; transport on top.
    const rate =
      v.border_tax_rate === "" || v.border_tax_rate === undefined ? 1 : Number(v.border_tax_rate);
    const border = Math.round(t.taxable * (rate || 0)) / 100;
    const vat = t.vat + Math.round(border * 13) / 100;
    const transport = Number(v.transport_cost) || 0;
    return [
      ["Goods", formatAmount(t.taxable)],
      [`Border tax (${rate || 0}%)`, formatAmount(border)],
      ["Taxable (goods + border tax)", formatAmount(t.taxable + border)],
      ["VAT (13%)", formatAmount(vat)],
      ["Transportation", formatAmount(transport)],
      ["Total (NPR)", formatAmount(t.taxable + border + vat + transport)],
    ];
  },
};

export default function PurchaseOrdersPage() {
  return (
    <DocPage
      title="Purchase orders"
      description="Order raw material from suppliers. Receive it against the order with a goods receipt."
      endpoint="purchases/orders"
      singular="purchase order"
      createRoles={["store", "accountant"]}
      form={form}
      editableStatus={["draft"]}
      searchHint="Search number or notes…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("supplier_name", "Supplier"),
        {
          id: "origin",
          header: "From",
          cell: ({ row }) =>
            row.original.origin === "india"
              ? `India · ${String(row.original.shipment_stage)}`
              : "Nepal",
          enableSorting: false,
        },
        moneyCol("total", "Total", { sort: true }),
      ]}
      filters={[
        {
          name: "status",
          label: "Statuses",
          type: "select",
          options: ["draft", "confirmed", "partially_received", "received", "cancelled"].map(
            (s) => ({ value: s, label: s.replace("_", " ") }),
          ),
        },
        {
          name: "supplier",
          label: "Suppliers",
          type: "select",
          optionsFrom: { endpoint: "masters/suppliers", label: (r) => String(r.name) },
        },
        { name: "date_from", label: "From", type: "date" },
        { name: "date_to", label: "To", type: "date" },
      ]}
      actionsFor={(d) => {
        if (d.status === "draft")
          return [
            {
              key: "confirm",
              label: "Confirm",
              confirm: "A confirmed order can no longer be edited and can be received against.",
            },
            {
              key: "cancel",
              label: "Cancel",
              destructive: true,
              confirm: "The draft order will be cancelled.",
            },
          ];
        if (d.status === "confirmed" || d.status === "partially_received")
          return [
            {
              key: "cancel",
              label: "Cancel order",
              destructive: true,
              confirm: "Not possible once goods have been received against it.",
            },
          ];
        return [];
      }}
      facts={(d) => [
        ["Supplier", String(d.supplier_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Expected", <DateText key="e" value={d.expected_date as string | null} />],
        ["Buying from", d.origin === "india" ? "India (import)" : "Nepal (local)"],
        ...(d.origin === "india"
          ? ([
              [
                `Border tax (${Number(d.border_tax_rate)}%)`,
                formatAmount(String(d.border_tax_amount)),
              ],
              ["Transportation", formatAmount(String(d.transport_cost))],
            ] as [string, string][])
          : []),
        ["Taxable", formatAmount(String(d.taxable_amount))],
        ["VAT", formatAmount(String(d.vat_amount))],
        ["Total", formatAmount(String(d.total))],
      ]}
      body={(d) => (
        <div className="space-y-4">
          <LinesTable
            rows={d.lines as Row[]}
            cols={[
              { key: "raw_material_name", label: "Raw material" },
              { key: "qty", label: "Ordered", kind: "qty" },
              { key: "received_qty", label: "Received", kind: "qty" },
              { key: "rate", label: "Rate", kind: "money" },
              { key: "vat_rate", label: "VAT %", kind: "int" },
              { key: "amount", label: "Amount", kind: "money" },
            ]}
          />
          {d.origin === "india" && d.status !== "cancelled" && <ShipmentPanel order={d} />}
        </div>
      )}
    />
  );
}
