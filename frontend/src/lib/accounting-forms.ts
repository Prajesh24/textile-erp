import type { DocFormConfig } from "@/components/doc-form";
import { formatAmount } from "@/lib/format";

const acct = (params?: Record<string, string>) => ({
  endpoint: "accounting/accounts",
  label: (r: Record<string, unknown>) => `${r.code} - ${r.name}`,
  params: { is_group: "false", ...params },
});
const sum = (lines: Record<string, string>[], key: string) =>
  lines.reduce((s, l) => s + (Number(l[key]) || 0), 0);

/** Manual journal voucher: debits must equal credits. */
export const JOURNAL_FORM: DocFormConfig = {
  endpoint: "accounting/journals",
  singular: "journal voucher",
  lineLabel: "line",
  submitLabel: "Post journal",
  header: [
    { name: "date", label: "Date", type: "date", required: true },
    { name: "narration", label: "Narration", type: "text", full: true },
  ],
  lines: [
    { name: "account", label: "Account", type: "fk", required: true, width: "1fr", fk: acct() },
    {
      name: "customer",
      label: "Customer (for receivable)",
      type: "fk",
      width: "11rem",
      fk: { endpoint: "masters/customers", label: (r) => String(r.name) },
    },
    {
      name: "supplier",
      label: "Supplier (for payable)",
      type: "fk",
      width: "11rem",
      fk: { endpoint: "masters/suppliers", label: (r) => String(r.name) },
    },
    { name: "debit", label: "Debit", type: "number", width: "8rem" },
    { name: "credit", label: "Credit", type: "number", width: "8rem" },
  ],
  validate: (v) => {
    const dr = sum(v.lines, "debit");
    const cr = sum(v.lines, "credit");
    if (v.lines.some((l) => !(Number(l.debit) > 0) === !(Number(l.credit) > 0)))
      return "Each line needs either a debit or a credit amount (not both).";
    return Math.abs(dr - cr) > 0.005
      ? `Debits ${formatAmount(dr)} and credits ${formatAmount(cr)} must be equal.`
      : null;
  },
  totals: (v) => {
    const dr = sum(v.lines, "debit");
    const cr = sum(v.lines, "credit");
    return [
      ["Total debit", formatAmount(dr)],
      ["Total credit", formatAmount(cr)],
      [Math.abs(dr - cr) < 0.005 ? "Balanced" : "Difference", formatAmount(Math.abs(dr - cr))],
    ];
  },
  toBody: (v) => ({
    date: v.date,
    narration: v.narration ?? "",
    lines: v.lines.map((l) => ({
      account: Number(l.account),
      debit: l.debit || "0",
      credit: l.credit || "0",
      ...(l.customer || l.supplier ? { party_id: Number(l.customer || l.supplier) } : {}),
    })),
  }),
};

/** Expense voucher: paid from cash/bank, or on credit to a supplier. */
export const EXPENSE_FORM: DocFormConfig = {
  endpoint: "accounting/vouchers/expense",
  singular: "expense voucher",
  lineLabel: "expense",
  submitLabel: "Post expense",
  header: [
    { name: "date", label: "Date", type: "date", required: true },
    {
      name: "paid_from",
      label: "Paid from (cash / bank)",
      type: "fk",
      fk: acct({ is_cash_bank: "true" }),
      hint: "Leave blank if on credit to a supplier",
    },
    {
      name: "supplier",
      label: "Or on credit to supplier",
      type: "fk",
      fk: { endpoint: "masters/suppliers", label: (r) => String(r.name) },
    },
    { name: "narration", label: "Narration", type: "text", full: true },
  ],
  lines: [
    {
      name: "account",
      label: "Expense account",
      type: "fk",
      required: true,
      width: "1fr",
      fk: acct({ type: "expense" }),
    },
    { name: "description", label: "Description", type: "text", width: "1fr" },
    { name: "amount", label: "Amount (before VAT)", type: "number", required: true, width: "9rem" },
    { name: "vat", label: "VAT amount", type: "number", width: "8rem", allowZero: true },
  ],
  toBody: (v) => ({
    date: v.date,
    paid_from: v.paid_from ? Number(v.paid_from) : null,
    supplier: v.supplier ? Number(v.supplier) : null,
    narration: v.narration ?? "",
    items: v.lines.map((l) => ({
      account: Number(l.account),
      description: l.description ?? "",
      amount: l.amount,
      vat: l.vat || "0",
    })),
  }),
  validate: (v) =>
    !v.paid_from && !v.supplier
      ? "Choose a cash/bank account, or a supplier for a credit expense."
      : null,
  totals: (v) => {
    const base = sum(v.lines, "amount");
    const vat = sum(v.lines, "vat");
    return [
      ["Expense", formatAmount(base)],
      ["VAT input", formatAmount(vat)],
      ["Total paid / payable", formatAmount(base + vat)],
    ];
  },
};
