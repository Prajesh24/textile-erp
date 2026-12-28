"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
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
import { lineAmounts } from "@/lib/calc";
import { formatAmount, formatMeters } from "@/lib/format";
import { useOptions, type Row } from "@/lib/query";
import type { Paginated } from "@/lib/types";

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

interface Price {
  rate: string;
  discount_pct: string;
  vat_rate: string;
}
interface Summary {
  outstanding: string | number;
  credit_limit: string | number;
  credit_days: number;
}

const trim = (v: unknown) =>
  String(v ?? "")
    .replace(/(\.\d*?)0+$/, "$1")
    .replace(/\.$/, "");

/** Sales invoice: pick rolls (or a delivery), set rate and discount per fabric, live VAT totals. */
export function SalesInvoiceForm({ initial, onDone }: { initial?: Row; onDone: () => void }) {
  const qc = useQueryClient();
  const today = new Date().toISOString().slice(0, 10);
  const deliveries = useOptions("sales/deliveries", (r) => `${r.number} - ${r.customer_name}`, {
    status: "posted",
  });
  const [customer, setCustomer] = useState(String(initial?.customer ?? ""));
  const [date, setDate] = useState(String(initial?.date ?? today));
  const [dueDate, setDueDate] = useState(String(initial?.due_date ?? ""));
  const [mode, setMode] = useState(String(initial?.payment_mode ?? "credit"));
  const [cashMethod, setCashMethod] = useState(String(initial?.cash_method ?? "cash"));
  const [delivery, setDelivery] = useState(String(initial?.delivery ?? ""));
  const [notes, setNotes] = useState(String(initial?.notes ?? ""));
  const [picking, setPicking] = useState(false);
  const [rolls, setRolls] = useState<PickedRoll[]>(
    ((initial?.rolls as Row[] | undefined) ?? []).map((r) => ({
      id: Number(r.roll),
      roll_no: String(r.roll_no),
      variant: Number(r.variant),
      variant_sku: String(r.variant_sku),
      variant_name: String(r.variant_name ?? r.variant_sku),
      length_m: String(r.length_m),
      grade: r.grade,
    })),
  );
  const [prices, setPrices] = useState<Record<number, Price>>(
    Object.fromEntries(
      ((initial?.lines as Row[] | undefined) ?? []).map((l) => [
        Number(l.variant),
        { rate: trim(l.rate), discount_pct: trim(l.discount_pct), vat_rate: trim(l.vat_rate) },
      ]),
    ),
  );

  // when an existing delivery is chosen its rolls become the invoice rolls
  const dn = useQuery({
    queryKey: ["delivery", delivery],
    queryFn: () => api<Row>(`sales/deliveries/${delivery}/`),
    enabled: !!delivery,
  });
  useEffect(() => {
    if (!dn.data) return;
    setRolls((dn.data.rolls as Row[]).map((r) => ({ ...r, id: Number(r.id) }) as PickedRoll));
    setCustomer(String(dn.data.customer));
  }, [dn.data]);

  const variantInfo = useQuery({
    queryKey: ["variant-prices"],
    queryFn: () => api<Paginated<Row>>("masters/variants/?page_size=1000"),
    staleTime: 60_000,
  });
  const defaultRate = (vid: number) =>
    trim((variantInfo.data?.results ?? []).find((v) => v.id === vid)?.selling_price);

  const summary = useQuery({
    queryKey: ["customer-summary", customer],
    queryFn: () => api<Summary>(`sales/customers/${customer}/summary/`),
    enabled: !!customer,
  });

  const groups = useMemo(() => {
    const g = new Map<number, { sku: string; rolls: number; meters: number }>();
    for (const r of rolls) {
      const e = g.get(r.variant) ?? { sku: String(r.variant_name ?? r.variant_sku), rolls: 0, meters: 0 };
      e.rolls += 1;
      e.meters += Number(r.length_m);
      g.set(r.variant, e);
    }
    return [...g.entries()];
  }, [rolls]);

  const priceOf = (vid: number): Price => ({
    rate: prices[vid]?.rate ?? defaultRate(vid),
    discount_pct: prices[vid]?.discount_pct ?? "0",
    vat_rate: prices[vid]?.vat_rate ?? "13",
  });
  const setPrice = (vid: number, patch: Partial<Price>) =>
    setPrices((p) => ({ ...p, [vid]: { ...priceOf(vid), ...patch } }));

  const totals = groups.reduce(
    (t, [vid, g]) => {
      const p = priceOf(vid);
      const a = lineAmounts({
        qty: g.meters,
        rate: p.rate,
        discount_pct: p.discount_pct,
        vat_rate: p.vat_rate,
      });
      return {
        taxable: t.taxable + a.taxable,
        vat: t.vat + a.vat,
        total: t.total + a.total,
        disc: t.disc + a.disc,
      };
    },
    { taxable: 0, vat: 0, total: 0, disc: 0 },
  );
  const limit = Number(summary.data?.credit_limit ?? 0);
  const projected = Number(summary.data?.outstanding ?? 0) + totals.total;
  const overLimit = mode === "credit" && limit > 0 && projected > limit;

  const save = useMutation({
    mutationFn: async (post: boolean) => {
      if (!customer) throw new Error("Choose a customer.");
      if (rolls.length === 0) throw new Error("Select at least one roll or a delivery.");
      for (const [vid, g] of groups)
        if (!(Number(priceOf(vid).rate) > 0)) throw new Error(`Set a rate for ${g.sku}.`);
      const body = JSON.stringify({
        customer: Number(customer),
        date,
        ...(dueDate ? { due_date: dueDate } : {}),
        payment_mode: mode,
        cash_method: cashMethod,
        notes,
        ...(delivery ? { delivery: Number(delivery) } : { roll_ids: rolls.map((r) => r.id) }),
        pricing: groups.map(([vid]) => ({
          variant: vid,
          rate: priceOf(vid).rate,
          discount_pct: priceOf(vid).discount_pct || "0",
          vat_rate: priceOf(vid).vat_rate || "13",
        })),
      });
      const saved = initial
        ? await api<Row>(`sales/invoices/${initial.id}/`, { method: "PUT", body })
        : await api<Row>("sales/invoices/", { method: "POST", body });
      if (!post) return { saved, warnings: [] as string[] };
      const posted = await api<Row>(`sales/invoices/${saved.id}/post/`, {
        method: "POST",
        body: "{}",
      });
      return { saved: posted, warnings: (posted.warnings as string[]) ?? [] };
    },
    onSuccess: ({ saved, warnings }, post) => {
      toast.success(post ? `Invoice ${saved.number} posted` : `Draft ${saved.number} saved`);
      warnings.forEach((w) => toast.warning(w, { duration: 12000 }));
      for (const key of ["sales/invoices", "sales/deliveries", "sales/orders"])
        qc.invalidateQueries({ queryKey: ["list", key] });
      qc.invalidateQueries({ queryKey: ["options"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone();
    },
    onError: (e) => toast.error(e.message),
  });

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-4">
        <FormField label="Customer *">
          <FkSelect
            field={CUSTOMER_FIELD}
            aria-label="Customer"
            value={customer}
            disabled={!!delivery || !!initial}
            onChange={(e) => setCustomer(e.target.value)}
                    />
        </FormField>
        <FormField label="Invoice date *">
          <Input
            type="date"
            aria-label="Invoice date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
          <BsHint value={date} />
        </FormField>
        <FormField label="Sale type">
          <Select aria-label="Sale type" value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="credit">On credit</option>
            <option value="cash">Cash (paid now)</option>
          </Select>
        </FormField>
        {mode === "cash" ? (
          <FormField label="Paid by">
            <Select
              aria-label="Paid by"
              value={cashMethod}
              onChange={(e) => setCashMethod(e.target.value)}
            >
              <option value="cash">Cash</option>
              <option value="bank">Bank</option>
            </Select>
          </FormField>
        ) : (
          <FormField label="Due date" hint="Blank = customer's credit days">
            <Input
              type="date"
              aria-label="Due date"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
          </FormField>
        )}
        {!initial && (
          <FormField
            label="From delivery challan"
            hint="Optional: invoices exactly the dispatched rolls"
          >
            <Select
              aria-label="Delivery"
              value={delivery}
              onChange={(e) => {
                setDelivery(e.target.value);
                if (!e.target.value) setRolls([]);
              }}
            >
              <option value="">— direct sale —</option>
              {deliveries.options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
          </FormField>
        )}
      </div>

      {customer && summary.data && (
        <p
          className={`rounded-md border px-3 py-2 text-sm ${overLimit ? "border-amber-300 bg-amber-50 text-amber-900" : "text-muted-foreground"}`}
        >
          Customer owes <b>NPR {formatAmount(summary.data.outstanding)}</b>
          {limit > 0 ? ` of a ${formatAmount(limit)} limit` : " (no credit limit set)"}.
          {overLimit &&
            ` This invoice would take them to ${formatAmount(projected)}, over the limit.`}
        </p>
      )}

      <section>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold">Rolls</h3>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!!delivery}
            onClick={() => setPicking(true)}
          >
            <Plus className="h-4 w-4" /> Select rolls
          </Button>
        </div>
        {rolls.length === 0 ? (
          <p className="rounded-md border border-dashed p-4 text-center text-sm text-muted-foreground">
            No rolls yet. Use “Select rolls” to search stock by roll number, quality, color or
            grade.
          </p>
        ) : (
          <div className="max-h-48 overflow-y-auto rounded-md border">
            <table className="w-full text-sm">
              <tbody>
                {rolls.map((r) => (
                  <tr key={r.id} className="border-b last:border-0">
                    <td className="px-3 py-1.5 font-medium">{r.roll_no}</td>
                    <td className="px-3 py-1.5">{String(r.variant_name ?? r.variant_sku)}</td>
                    <td className="px-3 py-1.5">Grade {String(r.grade)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {formatMeters(r.length_m)} m
                    </td>
                    <td className="w-10 px-2">
                      {!delivery && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          aria-label={`Remove ${r.roll_no}`}
                          onClick={() => setRolls((x) => x.filter((y) => y.id !== r.id))}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {groups.length > 0 && (
        <section>
          <h3 className="mb-2 text-sm font-semibold">Pricing</h3>
          <div className="mb-1 hidden gap-2 px-0.5 text-xs font-medium text-muted-foreground sm:grid sm:grid-cols-[1fr_6rem_6rem_6rem_5rem_8rem]">
            <span>Fabric</span>
            <span>Rate / m</span>
            <span>Discount %</span>
            <span>VAT %</span>
            <span className="text-right">Discount</span>
            <span className="text-right">Amount</span>
          </div>
          <div className="space-y-2">
            {groups.map(([vid, g]) => {
              const p = priceOf(vid);
              const a = lineAmounts({
                qty: g.meters,
                rate: p.rate,
                discount_pct: p.discount_pct,
                vat_rate: p.vat_rate,
              });
              return (
                <div
                  key={vid}
                  className="grid items-center gap-2 sm:grid-cols-[1fr_6rem_6rem_6rem_5rem_8rem]"
                >
                  <span className="text-sm">
                    <b>{g.sku}</b>{" "}
                    <span className="text-muted-foreground">
                      {g.rolls} rolls · {formatMeters(g.meters)} m
                    </span>
                  </span>
                  <Input
                    aria-label={`Rate for ${g.sku}`}
                    placeholder="Rate / m"
                    inputMode="decimal"
                    value={p.rate}
                    onChange={(e) => setPrice(vid, { rate: e.target.value })}
                  />
                  <Input
                    aria-label={`Discount for ${g.sku}`}
                    placeholder="Disc %"
                    inputMode="decimal"
                    value={p.discount_pct}
                    onChange={(e) => setPrice(vid, { discount_pct: e.target.value })}
                  />
                  <Input
                    aria-label={`VAT for ${g.sku}`}
                    placeholder="VAT %"
                    inputMode="decimal"
                    value={p.vat_rate}
                    onChange={(e) => setPrice(vid, { vat_rate: e.target.value })}
                  />
                  <span className="text-right text-xs text-muted-foreground">
                    - {formatAmount(a.disc)}
                  </span>
                  <span className="text-right text-sm font-medium tabular-nums">
                    {formatAmount(a.total)}
                  </span>
                </div>
              );
            })}
          </div>
          <dl className="mt-3 ml-auto max-w-xs space-y-1 text-sm">
            <div className="flex justify-between">
              <dt className="text-muted-foreground">Discount</dt>
              <dd className="tabular-nums">{formatAmount(totals.disc)}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-muted-foreground">Taxable</dt>
              <dd className="tabular-nums">{formatAmount(totals.taxable)}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-muted-foreground">VAT</dt>
              <dd className="tabular-nums">{formatAmount(totals.vat)}</dd>
            </div>
            <div className="flex justify-between border-t pt-1 font-semibold">
              <dt>Total (NPR)</dt>
              <dd className="tabular-nums">{formatAmount(totals.total)}</dd>
            </div>
          </dl>
        </section>
      )}

      <FormField label="Notes">
        <Textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </FormField>
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={save.isPending}
          onClick={() => save.mutate(false)}
        >
          Save draft
        </Button>
        <Button type="button" disabled={save.isPending} onClick={() => save.mutate(true)}>
          {save.isPending
            ? "Working…"
            : mode === "cash"
              ? "Save, post and take payment"
              : "Save and post"}
        </Button>
      </div>

      <RollPicker
        open={picking}
        onClose={() => setPicking(false)}
        excludeIds={rolls.map((r) => r.id)}
        onPick={(picked) => setRolls((x) => [...x, ...picked])}
      />
    </div>
  );
}
