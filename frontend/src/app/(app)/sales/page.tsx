"use client";

import { Download, Printer } from "lucide-react";
import { DateText } from "@/components/date-mode";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { SalesInvoiceForm } from "@/components/sales-invoice-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import type { Row } from "@/lib/query";

export default function SalesInvoicesPage() {
  return (
    <DocPage
      title="Sales invoices"
      description="VAT invoices for fabric sold by roll. Posting issues the rolls from stock and books revenue and cost of goods."
      endpoint="sales/invoices"
      singular="invoice"
      newLabel="New invoice"
      createRoles={["sales", "accountant"]}
      renderForm={({ initial, onDone }) => <SalesInvoiceForm initial={initial} onDone={onDone} />}
      editableStatus={["draft"]}
      searchHint="Search invoice, customer, roll no…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("customer_name", "Customer"),
        moneyCol("total", "Total", { sort: true }),
        moneyCol("outstanding", "Outstanding"),
        dateCol("due_date", "Due"),
        textCol("payment_mode", "Type", {
          render: (r) => (
            <Badge variant={r.payment_mode === "cash" ? "success" : "muted"}>
              {String(r.payment_mode)}
            </Badge>
          ),
        }),
      ]}
      filters={[
        {
          name: "status",
          label: "Statuses",
          type: "select",
          options: ["draft", "posted", "cancelled"].map((s) => ({ value: s, label: s })),
        },
        {
          name: "customer",
          label: "Customers",
          type: "select",
          optionsFrom: { endpoint: "masters/customers", label: (r) => String(r.name) },
        },
        {
          name: "payment_mode",
          label: "Types",
          type: "select",
          options: [
            { value: "credit", label: "Credit" },
            { value: "cash", label: "Cash" },
          ],
        },
        { name: "date_from", label: "From", type: "date" },
        { name: "date_to", label: "To", type: "date" },
      ]}
      actionsFor={(d, user) => {
        if (d.status === "draft")
          return [
            {
              key: "post",
              label: "Post",
              confirm:
                "Posting issues the rolls from stock and books receivable, sales, VAT and cost of goods. It cannot be edited afterwards.",
            },
            {
              key: "cancel",
              label: "Discard draft",
              destructive: true,
              confirm: "The draft will be cancelled.",
            },
          ].filter((a) => a.key !== "cancel" || ["admin", "accountant"].includes(user.role));
        if (d.status === "posted" && ["admin", "accountant"].includes(user.role))
          return [
            {
              key: "cancel",
              label: "Cancel (reverse)",
              destructive: true,
              confirm:
                "Rolls return to stock and the entries are reversed. Not possible while receipts or credit notes exist.",
            },
          ];
        return [];
      }}
      extra={(d) =>
        d.status === "posted" ? (
          <>
            <Button variant="outline" asChild>
              <a
                href={`/proxy/sales/invoices/${d.id}/pdf?html=1&print=1`}
                target="_blank"
                rel="noreferrer"
              >
                <Printer className="h-4 w-4" /> Print
              </a>
            </Button>
            <Button variant="outline" asChild>
              <a href={`/proxy/sales/invoices/${d.id}/pdf`} target="_blank" rel="noreferrer">
                <Download className="h-4 w-4" /> PDF
              </a>
            </Button>
          </>
        ) : null
      }
      facts={(d) => [
        ["Customer", String(d.customer_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Due", <DateText key="u" value={d.due_date as string | null} />],
        ["Type", String(d.payment_mode)],
        ["Order", String(d.order_number ?? "")],
        ["Delivery", String(d.delivery_number ?? "")],
        ["Taxable", formatAmount(String(d.taxable_amount))],
        ["VAT", formatAmount(String(d.vat_amount))],
        ["Total", formatAmount(String(d.total))],
        ["Paid", formatAmount(String(d.paid_amount))],
        ["Returned", formatAmount(String(d.returned_amount))],
        ["Outstanding", formatAmount(String(d.outstanding))],
        ["Printed", `${d.print_count}×`],
      ]}
      body={(d) => (
        <div className="space-y-4">
          <LinesTable
            rows={d.lines as Row[]}
            cols={[
              { key: "variant_name", label: "Fabric" },
              { key: "rolls_count", label: "Rolls", kind: "int" },
              { key: "meters", label: "Meters", kind: "qty" },
              { key: "rate", label: "Rate", kind: "money" },
              { key: "discount_amount", label: "Discount", kind: "money" },
              { key: "taxable", label: "Taxable", kind: "money" },
              { key: "vat", label: "VAT", kind: "money" },
              { key: "amount", label: "Total", kind: "money" },
            ]}
          />
          <p className="text-xs text-muted-foreground">
            Rolls: {(d.rolls as Row[]).map((r) => String(r.roll_no)).join(", ")}
          </p>
        </div>
      )}
    />
  );
}
