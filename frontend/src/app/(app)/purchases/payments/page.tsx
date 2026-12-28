"use client";

import { DateText } from "@/components/date-mode";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { PartyPaymentForm } from "@/components/party-payment-form";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import type { Row } from "@/lib/query";

export default function SupplierPaymentsPage() {
  return (
    <DocPage
      title="Supplier payments"
      description="Pay suppliers in cash or by bank and allocate to their invoices. Posted payments are immutable."
      endpoint="purchases/payments"
      singular="payment"
      newLabel="New payment"
      createRoles={["accountant"]}
      renderForm={({ onDone }) => <PartyPaymentForm kind="supplier" onDone={onDone} />}
      searchHint="Search number, supplier, reference…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("supplier_name", "Supplier"),
        moneyCol("amount", "Amount", { sort: true }),
        textCol("method", "Method"),
        textCol("reference", "Reference"),
        moneyCol("unallocated", "Advance"),
      ]}
      filters={[
        {
          name: "status",
          label: "Statuses",
          type: "select",
          options: ["posted", "cancelled"].map((s) => ({ value: s, label: s })),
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
      actionsFor={(d) =>
        d.status === "posted"
          ? [
              {
                key: "cancel",
                label: "Cancel (reverse)",
                destructive: true,
                confirm: "Reverses the payment in the books and re-opens the allocated invoices.",
              },
            ]
          : []
      }
      facts={(d) => [
        ["Supplier", String(d.supplier_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Amount", formatAmount(String(d.amount))],
        ["Paid from", String(d.account_name)],
        ["Method", String(d.method)],
        ["Reference", String(d.reference ?? "")],
      ]}
      body={(d) => (
        <LinesTable
          rows={d.allocations as Row[]}
          empty="Not allocated to any invoice (recorded as an advance)."
          cols={[
            { key: "invoice_number", label: "Invoice" },
            { key: "amount", label: "Allocated", kind: "money" },
          ]}
        />
      )}
    />
  );
}
