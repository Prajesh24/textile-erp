"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { BsHint } from "@/components/date-mode";
import { useUser } from "@/components/session";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/format";
import type { Row } from "@/lib/query";
import { cn } from "@/lib/utils";

const STEPS: { field: string; label: string; hint: string }[] = [
  {
    field: "bbni_date",
    label: "BBNI made and given to transport",
    hint: "Made at the bank when the order is placed",
  },
  { field: "border_arrival_date", label: "Yarn reached the border", hint: "" },
  {
    field: "border_tax_paid_date",
    label: "Border tax paid",
    hint: "Paid at the border; recorded in your books when you set the date",
  },
  {
    field: "delivered_date",
    label: "Delivered to the mill",
    hint: "Usually 3 to 4 days after the border. Marking it delivered adds the yarn to stock.",
  },
];

const daysBetween = (iso: string) => {
  const d = new Date(iso + "T00:00:00");
  const t = new Date();
  t.setHours(0, 0, 0, 0);
  return Math.round((d.getTime() - t.getTime()) / 86_400_000);
};

/** Stages of an import from India, with the dates filled in as each one happens. */
export function ShipmentPanel({ order }: { order: Row }) {
  const qc = useQueryClient();
  const user = useUser();
  const canEdit = ["admin", "store", "accountant"].includes(user.role);
  const { data } = useQuery({
    queryKey: ["po-shipment", order.id],
    queryFn: () => api<Row>(`purchases/orders/${order.id}/`),
    initialData: order,
  });
  const [bbniNo, setBbniNo] = useState<string | null>(null);
  const [method, setMethod] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: (body: Record<string, string | null>) =>
      api<Row>(`purchases/orders/${order.id}/shipment/`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (r) => {
      qc.setQueryData(["po-shipment", order.id], r);
      for (const k of ["list", "yarn-stock", "report", "options"])
        qc.invalidateQueries({ queryKey: [k] });
      const added =
        (r.stock_added as { name: string; qty: string; unit: string }[] | undefined) ?? [];
      if (added.length)
        toast.success(
          `Delivered. Added to stock: ${added
            .map(
              (a) =>
                `${Number(a.qty)} ${a.unit === "bag" ? (Number(a.qty) === 1 ? "bag" : "bags") : a.unit} of ${a.name}`,
            )
            .join(", ")}`,
          { duration: 8000 },
        );
      else toast.success("Shipment updated");
    },
    onError: (e) => toast.error(e.message),
  });

  const due = data.payment_due_date as string | null;
  const left = due ? daysBetween(due) : null;
  const border = Number(data.border_tax_amount ?? 0);
  const borderVat = Math.round(border * 13) / 100;
  // what the supplier bills; the border tax and its VAT are paid at the border instead
  const total = Number(data.total) - border - borderVat;
  const payMethod = method ?? (String(data.border_tax_method || "") || "cash");
  const paid = Number(data.paid_amount);
  const billed = Number(data.billed_amount);

  return (
    <div className="space-y-4 rounded-md border p-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Shipment from India</h3>
        <span className="text-sm text-muted-foreground">{String(data.shipment_stage)}</span>
      </div>
      <ol className="space-y-3">
        {STEPS.map((s) => {
          const value = (data[s.field] as string | null) ?? "";
          return (
            <li key={s.field} className="grid items-start gap-2 sm:grid-cols-[1.5rem_1fr_11rem]">
              <span
                className={cn(
                  "mt-1 flex h-5 w-5 items-center justify-center rounded-full border",
                  value ? "border-green-600 bg-green-600 text-white" : "border-muted-foreground/40",
                )}
                aria-hidden
              >
                {value && <Check className="h-3 w-3" />}
              </span>
              <div>
                <div className="text-sm font-medium">{s.label}</div>
                {s.hint && <div className="text-xs text-muted-foreground">{s.hint}</div>}
                {s.field === "border_tax_paid_date" && (
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <span>
                      NPR {formatAmount(border)} + VAT {formatAmount(borderVat)} = NPR{" "}
                      {formatAmount(border + borderVat)}. Counted in the yarn&apos;s cost.
                    </span>
                    <Select
                      aria-label="Border tax paid by"
                      className="h-8 w-28"
                      disabled={!canEdit || !!data.border_tax_posted}
                      value={payMethod}
                      onChange={(e) => setMethod(e.target.value)}
                    >
                      <option value="cash">Paid in cash</option>
                      <option value="bank">Paid by bank</option>
                    </Select>
                  </div>
                )}
                {s.field === "bbni_date" && (
                  <Input
                    aria-label="BBNI number"
                    placeholder="BBNI no."
                    className="mt-1 h-8 max-w-48"
                    disabled={!canEdit}
                    value={bbniNo ?? String(data.bbni_no ?? "")}
                    onChange={(e) => setBbniNo(e.target.value)}
                    onBlur={() => {
                      if (bbniNo !== null && bbniNo !== String(data.bbni_no ?? ""))
                        save.mutate({ bbni_no: bbniNo });
                    }}
                  />
                )}
              </div>
              <div>
                <Input
                  type="date"
                  aria-label={s.label}
                  className="h-9"
                  disabled={!canEdit || save.isPending}
                  value={value}
                  onChange={(e) =>
                    save.mutate({
                      [s.field]: e.target.value || null,
                      ...(s.field === "border_tax_paid_date" && e.target.value
                        ? { border_tax_method: payMethod }
                        : {}),
                    })
                  }
                />
                <BsHint value={value} />
              </div>
            </li>
          );
        })}
      </ol>

      <div className="grid items-start gap-2 border-t pt-3 sm:grid-cols-[1.5rem_1fr_11rem]">
        <span
          className={cn(
            "mt-1 flex h-5 w-5 items-center justify-center rounded-full border",
            total > 0 && paid >= total
              ? "border-green-600 bg-green-600 text-white"
              : "border-muted-foreground/40",
          )}
          aria-hidden
        >
          {total > 0 && paid >= total && <Check className="h-3 w-3" />}
        </span>
        <div>
          <div className="text-sm font-medium">Pay the whole amount</div>
          <div className="text-xs text-muted-foreground">
            Supplier total {formatAmount(total)} · billed {formatAmount(billed)} · paid{" "}
            {formatAmount(paid)}
          </div>
          {left !== null && paid < total && (
            <div
              className={cn(
                "text-xs font-medium",
                left < 0
                  ? "text-destructive"
                  : left <= 14
                    ? "text-amber-600"
                    : "text-muted-foreground",
              )}
            >
              {left < 0
                ? `Overdue by ${-left} day${left === -1 ? "" : "s"}`
                : left === 0
                  ? "Due today"
                  : `Due in ${left} day${left === 1 ? "" : "s"}`}
            </div>
          )}
        </div>
        <div>
          <Input
            type="date"
            aria-label="Payment due date"
            className="h-9"
            disabled={!canEdit || save.isPending}
            value={due ?? ""}
            onChange={(e) => save.mutate({ payment_due_date: e.target.value || null })}
          />
          <BsHint value={due ?? ""} />
          <div className="text-xs text-muted-foreground">Due date</div>
        </div>
      </div>
    </div>
  );
}
