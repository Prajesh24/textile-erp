"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { BsHint } from "@/components/date-mode";
import { FormField } from "@/components/form-field";
import { FkSelect } from "@/components/master-page";
import { RollPicker, type PickedRoll } from "@/components/roll-picker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import { formatAmount, formatMeters } from "@/lib/format";
import { useOptions, type Row } from "@/lib/query";

const CUSTOMER_FIELD = {
  name: "customer",
  label: "Customer",
  type: "fk",
  fk: {
    endpoint: "masters/customers",
    label: (r: Record<string, unknown>) => String(r.name),
    create: { singular: "customer" },
  },
} as const;

const today = () => new Date().toISOString().slice(0, 10);

/** Delivery challan: choose the customer and the exact rolls being dispatched. */
export function DeliveryForm({ initial, onDone }: { initial?: Row; onDone: () => void }) {
  const qc = useQueryClient();
  const orders = useOptions("sales/orders", (r) => `${r.number} - ${r.customer_name}`, {
    status: "confirmed",
  });
  const [customer, setCustomer] = useState(String(initial?.customer ?? ""));
  const [order, setOrder] = useState(String(initial?.order ?? ""));
  const [date, setDate] = useState(String(initial?.date ?? today()));
  const [vehicle, setVehicle] = useState(String(initial?.vehicle_no ?? ""));
  const [transporter, setTransporter] = useState(String(initial?.transporter ?? ""));
  const [notes, setNotes] = useState(String(initial?.notes ?? ""));
  const [picking, setPicking] = useState(false);
  const [rolls, setRolls] = useState<PickedRoll[]>(
    ((initial?.rolls as Row[] | undefined) ?? []).map(
      (r) => ({ ...r, id: Number(r.id) }) as PickedRoll,
    ),
  );
  const total = rolls.reduce((s, r) => s + Number(r.length_m), 0);

  const save = useMutation({
    mutationFn: () => {
      if (!customer) throw new Error("Choose a customer.");
      if (rolls.length === 0) throw new Error("Select at least one roll.");
      const body = JSON.stringify({
        customer: Number(customer),
        order: order ? Number(order) : null,
        date,
        vehicle_no: vehicle,
        transporter,
        notes,
        roll_ids: rolls.map((r) => r.id),
      });
      return initial
        ? api(`sales/deliveries/${initial.id}/`, { method: "PUT", body })
        : api("sales/deliveries/", { method: "POST", body });
    },
    onSuccess: () => {
      toast.success("Delivery saved as a draft. Post it to reserve the rolls.");
      qc.invalidateQueries({ queryKey: ["list", "sales/deliveries"] });
      onDone();
    },
    onError: (e) => toast.error(e.message),
  });

  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField label="Customer *">
          <FkSelect
            field={CUSTOMER_FIELD}
            aria-label="Customer"
            value={customer}
            onChange={(e) => setCustomer(e.target.value)}
                    />
        </FormField>
        <FormField label="Against order">
          <Select aria-label="Order" value={order} onChange={(e) => setOrder(e.target.value)}>
            <option value="">—</option>
            {orders.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label="Date *">
          <Input
            type="date"
            aria-label="Date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
          <BsHint value={date} />
        </FormField>
        <FormField label="Vehicle no.">
          <Input
            aria-label="Vehicle"
            value={vehicle}
            onChange={(e) => setVehicle(e.target.value)}
          />
        </FormField>
        <FormField label="Transporter">
          <Input
            aria-label="Transporter"
            value={transporter}
            onChange={(e) => setTransporter(e.target.value)}
          />
        </FormField>
      </div>
      <section>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold">
            Rolls ({rolls.length} · {formatMeters(total)} m)
          </h3>
          <Button type="button" variant="outline" size="sm" onClick={() => setPicking(true)}>
            <Plus className="h-4 w-4" /> Select rolls
          </Button>
        </div>
        {rolls.length > 0 && (
          <div className="max-h-52 overflow-y-auto rounded-md border">
            <table className="w-full text-sm">
              <tbody>
                {rolls.map((r) => (
                  <tr key={r.id} className="border-b last:border-0">
                    <td className="px-3 py-1.5 font-medium">{r.roll_no}</td>
                    <td className="px-3 py-1.5">{String(r.variant_name ?? r.variant_sku)}</td>
                    <td className="px-3 py-1.5">{String(r.color_name ?? "")}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {formatMeters(r.length_m)} m
                    </td>
                    <td className="w-10 px-2">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label={`Remove ${r.roll_no}`}
                        onClick={() => setRolls((x) => x.filter((y) => y.id !== r.id))}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <FormField label="Notes">
        <Textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </FormField>
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button disabled={save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? "Saving…" : "Save draft"}
        </Button>
      </div>
      <RollPicker
        open={picking}
        onClose={() => setPicking(false)}
        excludeIds={rolls.map((r) => r.id)}
        onPick={(p) => setRolls((x) => [...x, ...p])}
      />
    </div>
  );
}

/** Sales return (credit note): pick an invoice, then the rolls coming back. */
export function ReturnForm({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const invoices = useOptions("sales/invoices", (r) => `${r.number} - ${r.customer_name}`, {
    status: "posted",
  });
  const [invoice, setInvoice] = useState("");
  const [date, setDate] = useState(today());
  const [reason, setReason] = useState("");
  const [chosen, setChosen] = useState<number[]>([]);
  const inv = useQuery({
    queryKey: ["invoice-for-return", invoice],
    queryFn: () => api<Row>(`sales/invoices/${invoice}/`),
    enabled: !!invoice,
  });
  const rolls = ((inv.data?.rolls as Row[] | undefined) ?? []).filter((r) => !r.returned);
  const lines = (inv.data?.lines as Row[] | undefined) ?? [];
  // estimate of the credit: pro-rata of each fabric's net rate
  const estimate = chosen.reduce((sum, id) => {
    const r = rolls.find((x) => x.id === id);
    const l = lines.find((x) => x.variant === r?.variant);
    if (!r || !l) return sum;
    const perMeter = Number(l.taxable) / Number(l.meters);
    return sum + Number(r.length_m) * perMeter * (1 + Number(l.vat_rate) / 100);
  }, 0);

  const save = useMutation({
    mutationFn: () => {
      if (!invoice) throw new Error("Choose the invoice.");
      if (!reason.trim()) throw new Error("A reason is required.");
      if (chosen.length === 0) throw new Error("Select the rolls being returned.");
      return api("sales/returns/", {
        method: "POST",
        body: JSON.stringify({ invoice: Number(invoice), date, reason, invoice_roll_ids: chosen }),
      });
    },
    onSuccess: () => {
      toast.success("Credit note posted; the rolls are back in stock");
      for (const k of ["sales/returns", "sales/invoices"])
        qc.invalidateQueries({ queryKey: ["list", k] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone();
    },
    onError: (e) => toast.error(e.message),
  });

  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField label="Invoice *">
          <Select
            aria-label="Invoice"
            value={invoice}
            onChange={(e) => {
              setInvoice(e.target.value);
              setChosen([]);
            }}
          >
            <option value="">Select…</option>
            {invoices.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label="Return date *">
          <Input
            type="date"
            aria-label="Return date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
          <BsHint value={date} />
        </FormField>
        <FormField label="Reason *">
          <Input
            aria-label="Reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Shade mismatch"
          />
        </FormField>
      </div>
      {invoice && (
        <section>
          <h3 className="mb-2 text-sm font-semibold">Rolls on this invoice</h3>
          {rolls.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {inv.isLoading ? "Loading…" : "All rolls have already been returned."}
            </p>
          ) : (
            <div className="max-h-56 overflow-y-auto rounded-md border">
              <table className="w-full text-sm">
                <tbody>
                  {rolls.map((r) => (
                    <tr
                      key={String(r.id)}
                      className="cursor-pointer border-b last:border-0 hover:bg-muted/30"
                      onClick={() =>
                        setChosen((c) =>
                          c.includes(Number(r.id))
                            ? c.filter((x) => x !== Number(r.id))
                            : [...c, Number(r.id)],
                        )
                      }
                    >
                      <td className="w-10 px-3 py-2">
                        <input
                          type="checkbox"
                          aria-label={`Return ${r.roll_no}`}
                          checked={chosen.includes(Number(r.id))}
                          readOnly
                        />
                      </td>
                      <td className="px-3 py-2 font-medium">{String(r.roll_no)}</td>
                      <td className="px-3 py-2">{String(r.variant_name ?? r.variant_sku)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {formatMeters(String(r.length_m))} m
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {chosen.length > 0 && (
            <p className="mt-2 text-right text-sm">
              {chosen.length} roll(s) · estimated credit incl. VAT{" "}
              <b className="tabular-nums">NPR {formatAmount(estimate)}</b>
            </p>
          )}
        </section>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button disabled={save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? "Posting…" : "Post credit note"}
        </Button>
      </div>
    </div>
  );
}
