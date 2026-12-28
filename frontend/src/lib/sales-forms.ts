import type { DocFormConfig } from "@/components/doc-form";
import { sumLines } from "@/lib/calc";
import { formatAmount } from "@/lib/format";

const pricedLines: DocFormConfig["lines"] = [
  {
    name: "variant",
    label: "Fabric (quality - color)",
    type: "fk",
    required: true,
    width: "1fr",
    fk: { endpoint: "masters/variants" },
  },
  { name: "qty_m", label: "Meters", type: "number", required: true, width: "7rem" },
  {
    name: "rate",
    label: "Rate / m",
    type: "number",
    required: true,
    allowZero: true,
    width: "7rem",
  },
  { name: "discount_pct", label: "Disc %", type: "number", width: "5rem", defaultValue: "0" },
  { name: "vat_rate", label: "VAT %", type: "number", width: "5rem", defaultValue: "13" },
  {
    name: "amount",
    label: "Amount",
    type: "number",
    width: "8rem",
    computed: (l) =>
      formatAmount(
        sumLines([
          { qty: l.qty_m, rate: l.rate, discount_pct: l.discount_pct, vat_rate: l.vat_rate },
        ]).total,
      ),
  },
];

const totals: DocFormConfig["totals"] = (v) => {
  const t = sumLines(
    v.lines.map((l) => ({
      qty: l.qty_m,
      rate: l.rate,
      discount_pct: l.discount_pct,
      vat_rate: l.vat_rate,
    })),
  );
  return [
    ["Discount", formatAmount(t.disc)],
    ["Taxable", formatAmount(t.taxable)],
    ["VAT", formatAmount(t.vat)],
    ["Total (NPR)", formatAmount(t.total)],
  ];
};

const customer = {
  name: "customer",
  label: "Customer",
  type: "fk",
  required: true,
  fk: {
    endpoint: "masters/customers",
    label: (r: Record<string, unknown>) => String(r.name),
    create: { singular: "customer" },
  },
} as const;

export const QUOTATION_FORM: DocFormConfig = {
  endpoint: "sales/quotations",
  singular: "quotation",
  lineLabel: "item",
  header: [
    customer,
    { name: "date", label: "Date", type: "date", required: true },
    { name: "valid_until", label: "Valid until", type: "date", blank: "null" },
    { name: "notes", label: "Notes", type: "textarea", full: true },
  ],
  lines: pricedLines,
  totals,
};

export const ORDER_FORM: DocFormConfig = {
  endpoint: "sales/orders",
  singular: "sales order",
  lineLabel: "item",
  header: [
    customer,
    { name: "date", label: "Order date", type: "date", required: true },
    { name: "delivery_date", label: "Deliver by", type: "date", blank: "null" },
    { name: "notes", label: "Notes", type: "textarea", full: true },
  ],
  lines: pricedLines,
  totals,
};
