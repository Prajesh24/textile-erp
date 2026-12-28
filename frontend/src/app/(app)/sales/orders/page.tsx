"use client";

import { DateText } from "@/components/date-mode";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { formatAmount } from "@/lib/format";
import { ORDER_FORM } from "@/lib/sales-forms";
import type { Row } from "@/lib/query";

export default function SalesOrdersPage() {
  return (
    <DocPage
      title="Sales orders"
      description="Confirmed customer orders. They complete automatically as invoices cover the ordered meters."
      endpoint="sales/orders"
      singular="sales order"
      createRoles={["sales", "accountant"]}
      form={ORDER_FORM}
      editableStatus={["draft"]}
      searchHint="Search number, customer…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("customer_name", "Customer"),
        dateCol("delivery_date", "Deliver by"),
        moneyCol("total", "Total", { sort: true }),
      ]}
      filters={[
        {
          name: "status",
          label: "Statuses",
          type: "select",
          options: ["draft", "confirmed", "completed", "cancelled"].map((s) => ({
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
        if (d.status === "draft")
          return [
            {
              key: "confirm",
              label: "Confirm",
              confirm: "A confirmed order can be delivered and invoiced.",
            },
            {
              key: "cancel",
              label: "Cancel",
              destructive: true,
              confirm: "The draft will be cancelled.",
            },
          ];
        if (d.status === "confirmed")
          return [
            {
              key: "cancel",
              label: "Cancel order",
              destructive: true,
              confirm: "Not possible while invoices or deliveries are open against it.",
            },
          ];
        return [];
      }}
      facts={(d) => [
        ["Customer", String(d.customer_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Deliver by", <DateText key="b" value={d.delivery_date as string | null} />],
        ["Total", formatAmount(String(d.total))],
      ]}
      body={(d) => (
        <LinesTable
          rows={d.lines as Row[]}
          cols={[
            { key: "variant_name", label: "Fabric" },
            { key: "qty_m", label: "Ordered (m)", kind: "qty" },
            { key: "invoiced_m", label: "Invoiced (m)", kind: "qty" },
            { key: "rate", label: "Rate", kind: "money" },
            { key: "amount", label: "Total", kind: "money" },
          ]}
        />
      )}
    />
  );
}
