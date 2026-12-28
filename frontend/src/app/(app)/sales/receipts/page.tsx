"use client";

import { DateText } from "@/components/date-mode";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { PartyPaymentForm } from "@/components/party-payment-form";
import { Badge } from "@/components/ui/badge";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import type { Row } from "@/lib/query";

export default function ReceiptsPage() {
  return (
    <DocPage
      title="Customer receipts"
      description="Money received from customers, allocated to their invoices. Posted receipts are immutable."
      endpoint="sales/receipts"
      singular="receipt"
      newLabel="New receipt"
      createRoles={["sales", "accountant"]}
      renderForm={({ onDone }) => <PartyPaymentForm kind="customer" onDone={onDone} />}
      searchHint="Search number, customer, reference…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("customer_name", "Customer"),
        moneyCol("amount", "Amount", { sort: true }),
        textCol("method", "Method"),
        textCol("reference", "Reference", {
          render: (r) => (
            <span>
              {String(r.reference ?? "") || "—"}{" "}
              {Boolean(r.is_auto) && <Badge variant="muted">cash sale</Badge>}
            </span>
          ),
        }),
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
          name: "customer",
          label: "Customers",
          type: "select",
          optionsFrom: { endpoint: "masters/customers", label: (r) => String(r.name) },
        },
        { name: "date_from", label: "From", type: "date" },
        { name: "date_to", label: "To", type: "date" },
      ]}
      actionsFor={(d, user) =>
        d.status === "posted" && ["admin", "accountant"].includes(user.role)
          ? [
              {
                key: "cancel",
                label: "Cancel (reverse)",
                destructive: true,
                confirm: "Reverses the receipt in the books and re-opens the allocated invoices.",
              },
            ]
          : []
      }
      facts={(d) => [
        ["Customer", String(d.customer_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Amount", formatAmount(String(d.amount))],
        ["Received in", String(d.account_name)],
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
