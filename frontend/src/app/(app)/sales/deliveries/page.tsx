"use client";

import { Printer } from "lucide-react";
import { DateText } from "@/components/date-mode";
import { DeliveryForm } from "@/components/delivery-return-forms";
import { DocPage } from "@/components/doc-page";
import { LinesTable } from "@/components/lines-table";
import { Button } from "@/components/ui/button";
import { dateCol, qtyCol, textCol } from "@/lib/columns";
import { formatMeters } from "@/lib/format";
import type { Row } from "@/lib/query";

export default function DeliveriesPage() {
  return (
    <DocPage
      title="Delivery challans"
      description="Dispatching reserves the specific rolls so nobody else sells them. Stock is issued when you invoice."
      endpoint="sales/deliveries"
      singular="delivery"
      newLabel="New delivery"
      createRoles={["sales", "accountant"]}
      renderForm={({ initial, onDone }) => <DeliveryForm initial={initial} onDone={onDone} />}
      editableStatus={["draft"]}
      searchHint="Search number, customer, vehicle…"
      columns={[
        dateCol("date", "Date", { sort: true }),
        textCol("customer_name", "Customer"),
        textCol("vehicle_no", "Vehicle"),
        qtyCol("total_meters", "Meters"),
        textCol("order_number", "Order"),
      ]}
      filters={[
        {
          name: "status",
          label: "Statuses",
          type: "select",
          options: ["draft", "posted", "invoiced", "cancelled"].map((s) => ({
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
              key: "post",
              label: "Dispatch",
              confirm: "The rolls are reserved for this customer until invoiced or cancelled.",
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
              label: "Cancel dispatch",
              destructive: true,
              confirm: "The reserved rolls go back into free stock.",
            },
          ];
        return [];
      }}
      extra={(d) =>
        ["posted", "invoiced"].includes(String(d.status)) ? (
          <Button variant="outline" asChild>
            <a
              href={`/proxy/sales/deliveries/${d.id}/pdf?html=1&print=1`}
              target="_blank"
              rel="noreferrer"
            >
              <Printer className="h-4 w-4" /> Print challan
            </a>
          </Button>
        ) : null
      }
      facts={(d) => [
        ["Customer", String(d.customer_name)],
        ["Date", <DateText key="d" value={String(d.date)} />],
        ["Vehicle", String(d.vehicle_no ?? "")],
        ["Transporter", String(d.transporter ?? "")],
        ["Order", String(d.order_number ?? "")],
        ["Total", `${formatMeters(String(d.total_meters))} m`],
      ]}
      body={(d) => (
        <LinesTable
          rows={d.rolls as Row[]}
          cols={[
            { key: "roll_no", label: "Roll no." },
            { key: "quality_name", label: "Quality" },
            { key: "color_name", label: "Color" },
            { key: "grade", label: "Grade" },
            { key: "length_m", label: "Meters", kind: "qty" },
          ]}
        />
      )}
    />
  );
}
