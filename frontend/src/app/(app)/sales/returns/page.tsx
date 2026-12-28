"use client";

import { Printer } from "lucide-react";
import { DateText } from "@/components/date-mode";
import { ReturnForm } from "@/components/delivery-return-forms";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { Button } from "@/components/ui/button";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import type { Row } from "@/lib/query";

export default function ReturnsPage() {
  return (
    <DocPage
      title="Sales returns (credit notes)"
      description="Returned rolls go back into stock at their original cost; the customer is credited with VAT."
      endpoint="sales/returns"
      singular="credit note"
      newLabel="New return"
      createRoles={["sales", "accountant"]}
      renderForm={({ onDone }) => <ReturnForm onDone={onDone} />}
      searchHint="Search number, invoice, reason…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("customer_name", "Customer"),
        textCol("invoice_number", "Invoice"),
        moneyCol("total", "Credit", { sort: true }),
        textCol("reason", "Reason"),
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
      ]}
      actionsFor={(d, user) =>
        d.status === "posted" && ["admin", "accountant"].includes(user.role)
          ? [
              {
                key: "cancel",
                label: "Cancel (reverse)",
                destructive: true,
                confirm:
                  "The rolls leave stock again and the credit is reversed. Not possible if a roll was resold.",
              },
            ]
          : []
      }
      extra={(d) => (
        <Button variant="outline" asChild>
          <a
            href={`/proxy/sales/returns/${d.id}/pdf?html=1&print=1`}
            target="_blank"
            rel="noreferrer"
          >
            <Printer className="h-4 w-4" /> Print
          </a>
        </Button>
      )}
      facts={(d) => [
        ["Customer", String(d.customer_name)],
        ["Invoice", String(d.invoice_number)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Reason", String(d.reason)],
        ["Taxable", formatAmount(String(d.taxable_amount))],
        ["VAT", formatAmount(String(d.vat_amount))],
        ["Total credit", formatAmount(String(d.total))],
      ]}
      body={(d) => (
        <LinesTable
          rows={d.lines as Row[]}
          cols={[
            { key: "roll_no", label: "Roll" },
            { key: "variant_name", label: "Fabric" },
            { key: "meters", label: "Meters", kind: "qty" },
            { key: "taxable", label: "Taxable", kind: "money" },
            { key: "vat", label: "VAT", kind: "money" },
          ]}
        />
      )}
    />
  );
}
