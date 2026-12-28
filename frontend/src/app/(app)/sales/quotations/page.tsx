"use client";

import { DateText } from "@/components/date-mode";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import { QUOTATION_FORM } from "@/lib/sales-forms";
import type { Row } from "@/lib/query";

export default function QuotationsPage() {
  return (
    <DocPage
      title="Quotations"
      description="Price offers to customers. Convert an accepted quotation into a sales order."
      endpoint="sales/quotations"
      singular="quotation"
      createRoles={["sales", "accountant"]}
      form={QUOTATION_FORM}
      editableStatus={["draft"]}
      searchHint="Search number, customer…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("customer_name", "Customer"),
        dateCol("valid_until", "Valid until"),
        moneyCol("total", "Total", { sort: true }),
        textCol("order_number", "Order"),
      ]}
      filters={[
        {
          name: "status",
          label: "Statuses",
          type: "select",
          options: ["draft", "sent", "accepted", "rejected", "converted"].map((s) => ({
            value: s,
            label: s,
          })),
        },
        {
          name: "customer",
          label: "Customers",
          type: "select",
          optionsFrom: { endpoint: "masters/customers", label: (r) => String(r.name) },
        },
      ]}
      actionsFor={(d) => {
        const s = String(d.status);
        const out = [];
        if (s === "draft")
          out.push({
            key: "send",
            label: "Mark as sent",
            confirm: "The quotation is locked once sent.",
          });
        if (["draft", "sent"].includes(s))
          out.push(
            { key: "accept", label: "Accept", confirm: "The customer accepted this quotation." },
            {
              key: "reject",
              label: "Reject",
              destructive: true,
              confirm: "The customer declined.",
            },
          );
        if (["draft", "sent", "accepted"].includes(s))
          out.push({
            key: "convert",
            label: "Convert to order",
            confirm: "Creates a draft sales order with the same lines.",
          });
        return out;
      }}
      facts={(d) => [
        ["Customer", String(d.customer_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Valid until", <DateText key="v" value={d.valid_until as string | null} />],
        ["Total", formatAmount(String(d.total))],
        ["Order", String(d.order_number ?? "")],
      ]}
      body={(d) => (
        <LinesTable
          rows={d.lines as Row[]}
          cols={[
            { key: "variant_name", label: "Fabric" },
            { key: "qty_m", label: "Meters", kind: "qty" },
            { key: "rate", label: "Rate", kind: "money" },
            { key: "discount_pct", label: "Disc %", kind: "int" },
            { key: "taxable", label: "Taxable", kind: "money" },
            { key: "amount", label: "Total", kind: "money" },
          ]}
        />
      )}
    />
  );
}
