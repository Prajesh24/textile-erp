"use client";

import { DateText } from "@/components/date-mode";
import { type DocFormConfig } from "@/components/doc-form";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { sumLines } from "@/lib/calc";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import { materialLabel } from "@/lib/labels";
import type { Row } from "@/lib/query";

const form: DocFormConfig = {
  endpoint: "purchases/invoices",
  singular: "purchase invoice",
  lineLabel: "line",
  optionalLines: true,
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
      name: "receipt",
      label: "Goods receipt to bill",
      type: "fk",
      fk: {
        endpoint: "purchases/receipts",
        label: (r) => `${r.number} - ${r.supplier_name}`,
        params: { status: "posted" },
      },
      hint: "Optional. Pick a receipt to bill stock already received. Otherwise add lines below: yarn you bought goes into stock when you post, expenses go to their account.",
    },
    { name: "supplier_bill_no", label: "Supplier's bill no.", type: "text" },
    { name: "date", label: "Invoice date", type: "date", required: true },
    {
      name: "due_date",
      label: "Due date",
      type: "date",
      blank: "null",
      hint: "Blank = supplier's credit days",
    },
    { name: "notes", label: "Notes", type: "textarea", full: true },
  ],
  lines: [
    {
      name: "raw_material",
      label: "Yarn / material (goes into stock)",
      type: "fk",
      width: "1fr",
      fk: {
        endpoint: "masters/raw-materials",
        label: materialLabel,
        create: { singular: "yarn", kind: "yarn" },
      },
    },
    {
      name: "account",
      label: "or Expense account",
      type: "fk",
      width: "1fr",
      fk: {
        endpoint: "accounting/accounts",
        label: (r) => `${r.code} - ${r.name}`,
        params: { type: "expense", is_group: "false" },
      },
    },
    { name: "description", label: "Description", type: "text", width: "1fr" },
    { name: "qty", label: "Qty", type: "number", width: "5rem", defaultValue: "1" },
    { name: "rate", label: "Rate", type: "number", width: "8rem" },
    { name: "vat_rate", label: "VAT %", type: "number", width: "5rem", defaultValue: "13" },
    {
      name: "amount",
      label: "Amount",
      type: "number",
      width: "8rem",
      computed: (l) => formatAmount(sumLines([l]).total),
    },
  ],
  validate: (v) => {
    if (v.receipt) return null;
    const rows = v.lines.filter((l) => l.account || l.raw_material || l.rate);
    if (rows.length === 0) return "Pick a goods receipt, or add at least one line.";
    if (rows.some((l) => !!l.account === !!l.raw_material))
      return "Each line needs either a yarn / material or an expense account (not both).";
    if (rows.some((l) => !l.rate)) return "Each line needs a rate.";
    return null;
  },
  totals: (v) => {
    if (v.receipt) return [["Taken from the goods receipt", "—"]];
    const t = sumLines(v.lines.filter((l) => l.rate));
    return [
      ["Taxable", formatAmount(t.taxable)],
      ["VAT", formatAmount(t.vat)],
      ["Total (NPR)", formatAmount(t.total)],
    ];
  },
};

export default function PurchaseInvoicesPage() {
  return (
    <DocPage
      title="Purchase invoices"
      description="Supplier bills. Posting creates the payable and the input VAT. Yarn on an invoice is added to stock when you post."
      endpoint="purchases/invoices"
      singular="purchase invoice"
      createRoles={["accountant"]}
      form={form}
      editableStatus={["draft"]}
      searchHint="Search number, supplier, bill no…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("supplier_name", "Supplier"),
        textCol("supplier_bill_no", "Bill no."),
        moneyCol("total", "Total", { sort: true }),
        moneyCol("outstanding", "Outstanding"),
        dateCol("due_date", "Due"),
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
                "Posting books the payable (Accounts Payable) and input VAT, and adds any yarn on the invoice to stock. It cannot be edited afterwards.",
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
                "Reverses the entries and takes any yarn it added back out of stock. Not possible while payments are allocated to it, or if that yarn has already been used.",
            },
          ];
        return [];
      }}
      facts={(d) => [
        ["Supplier", String(d.supplier_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Due", <DateText key="u" value={d.due_date as string | null} />],
        ["Bill no.", String(d.supplier_bill_no ?? "")],
        ["Receipt", String(d.receipt_number ?? "")],
        ["Taxable", formatAmount(String(d.taxable_amount))],
        ["VAT", formatAmount(String(d.vat_amount))],
        ["Total", formatAmount(String(d.total))],
        ["Paid", formatAmount(String(d.paid_amount))],
        ["Outstanding", formatAmount(String(d.outstanding))],
      ]}
      body={(d) => (
        <LinesTable
          rows={d.lines as Row[]}
          cols={[
            {
              key: "raw_material_name",
              label: "Item",
              render: (r) =>
                String(r.raw_material_name ?? r.account_name ?? "") +
                (r.description ? ` - ${r.description}` : ""),
            },
            { key: "qty", label: "Qty", kind: "qty" },
            { key: "rate", label: "Rate", kind: "money" },
            { key: "vat_rate", label: "VAT %", kind: "int" },
            { key: "amount", label: "Amount", kind: "money" },
          ]}
        />
      )}
    />
  );
}
