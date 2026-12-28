"use client";

import { DateText } from "@/components/date-mode";
import { type DocFormConfig } from "@/components/doc-form";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import { materialLabel } from "@/lib/labels";
import type { Row } from "@/lib/query";

const form: DocFormConfig = {
  endpoint: "purchases/receipts",
  singular: "goods receipt",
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
      name: "order",
      label: "Against order",
      type: "fk",
      fk: {
        endpoint: "purchases/orders",
        label: (r) => `${r.number} - ${r.supplier_name}`,
        params: { status: "confirmed" },
      },
      hint: "Optional. Receiving against an order uses its rates.",
    },
    {
      name: "warehouse",
      label: "Receive into",
      type: "fk",
      hint: "Optional. Blank = main store.",
      fk: { endpoint: "masters/warehouses" },
    },
    { name: "date", label: "Receipt date", type: "date", required: true },
    { name: "supplier_ref", label: "Supplier challan no.", type: "text" },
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
    { name: "qty", label: "Quantity received", type: "number", required: true, width: "10rem" },
    {
      name: "rate",
      label: "Rate (blank = order rate)",
      type: "number",
      allowZero: true,
      width: "11rem",
    },
  ],
  hint: "Posting adds the quantities to stock at these rates. Rates are required when there is no order.",
};

export default function GoodsReceiptsPage() {
  return (
    <DocPage
      title="Goods receipts (GRN)"
      description="Receiving raw material posts it into stock. Invoice the receipt afterwards."
      endpoint="purchases/receipts"
      singular="goods receipt"
      createRoles={["store", "accountant"]}
      form={form}
      editableStatus={["draft"]}
      searchHint="Search number, challan…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("supplier_name", "Supplier"),
        textCol("order_number", "Order"),
        textCol("warehouse_code", "Warehouse"),
        moneyCol("total_value", "Value"),
        textCol("invoice_number", "Invoice"),
      ]}
      filters={[
        {
          name: "status",
          label: "Statuses",
          type: "select",
          options: ["draft", "posted", "cancelled"].map((s) => ({ value: s, label: s })),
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
              key: "post",
              label: "Post",
              confirm:
                "Posting adds the goods to stock and books Inventory against Goods Received Not Invoiced.",
            },
            {
              key: "cancel",
              label: "Cancel",
              destructive: true,
              confirm: "The draft will be cancelled.",
            },
          ];
        if (d.status === "posted")
          return [
            {
              key: "cancel",
              label: "Cancel (reverse)",
              destructive: true,
              confirm:
                "Removes the goods from stock by reversing entries. Not possible if the stock was used or the receipt is invoiced.",
            },
          ];
        return [];
      }}
      facts={(d) => [
        ["Supplier", String(d.supplier_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Order", String(d.order_number ?? "")],
        ["Warehouse", String(d.warehouse_code)],
        ["Challan", String(d.supplier_ref ?? "")],
        ["Value", formatAmount(String(d.total_value))],
        ["Invoice", String(d.invoice_number ?? "")],
      ]}
      body={(d) => (
        <LinesTable
          rows={d.lines as Row[]}
          cols={[
            { key: "raw_material_name", label: "Raw material" },
            { key: "qty", label: "Quantity", kind: "qty" },
            { key: "rate", label: "Rate", kind: "money" },
            { key: "amount", label: "Value", kind: "money" },
          ]}
        />
      )}
    />
  );
}
