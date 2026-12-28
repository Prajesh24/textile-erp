"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { BsHint, DateText } from "@/components/date-mode";
import { FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/format";
import { useOptions } from "@/lib/query";

interface OpenInvoice {
  id: number;
  number: string;
  date: string;
  due_date: string | null;
  outstanding: string | number;
}
interface Summary {
  name: string;
  outstanding: string | number;
  credit_limit?: string | number;
  available_credit?: string | number | null;
  open_invoices: OpenInvoice[];
}

const schema = z.object({
  party: z.string().min(1, "Required"),
  date: z.string().min(1, "Required"),
  amount: z.string().refine((v) => Number(v) > 0, "Must be greater than 0"),
  method: z.enum(["cash", "bank", "cheque"]),
  account: z.string(),
  reference: z.string(),
  notes: z.string(),
});
type Values = z.infer<typeof schema>;

const KINDS = {
  supplier: {
    endpoint: "purchases/payments",
    partyEndpoint: "masters/suppliers",
    summary: (id: string) => `purchases/suppliers/${id}/summary`,
    partyLabel: "Supplier",
    verb: "Payment",
    balanceLabel: "We owe",
  },
  customer: {
    endpoint: "sales/receipts",
    partyEndpoint: "masters/customers",
    summary: (id: string) => `sales/customers/${id}/summary`,
    partyLabel: "Customer",
    verb: "Receipt",
    balanceLabel: "Customer owes",
  },
} as const;

/** Payment to a supplier / receipt from a customer, optionally allocated to open invoices. */
export function PartyPaymentForm({
  kind,
  onDone,
}: {
  kind: "supplier" | "customer";
  onDone: () => void;
}) {
  const k = KINDS[kind];
  const qc = useQueryClient();
  const parties = useOptions(k.partyEndpoint, (r) => String(r.name));
  const accounts = useOptions("accounting/accounts", (r) => `${r.code} - ${r.name}`, {
    is_cash_bank: "true",
  });
  const [alloc, setAlloc] = useState<Record<number, string>>({});
  const {
    register,
    handleSubmit,
    watch,
    formState: { errors },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      party: "",
      date: new Date().toISOString().slice(0, 10),
      amount: "",
      method: "cash",
      account: "",
      reference: "",
      notes: "",
    },
  });
  const party = watch("party");
  const amount = Number(watch("amount")) || 0;
  const summary = useQuery({
    queryKey: ["party-summary", kind, party],
    queryFn: () => api<Summary>(k.summary(party)),
    enabled: !!party,
  });
  useEffect(() => setAlloc({}), [party]);
  const allocated = Object.values(alloc).reduce((s, v) => s + (Number(v) || 0), 0);

  function autoAllocate() {
    let left = amount;
    const next: Record<number, string> = {};
    for (const inv of summary.data?.open_invoices ?? []) {
      const take = Math.min(left, Number(inv.outstanding));
      if (take > 0) next[inv.id] = take.toFixed(2);
      left -= take;
    }
    setAlloc(next);
  }

  const save = useMutation({
    mutationFn: (v: Values) =>
      api(`${k.endpoint}/`, {
        method: "POST",
        body: JSON.stringify({
          [kind]: Number(v.party),
          date: v.date,
          amount: v.amount,
          method: v.method,
          ...(v.account ? { account: Number(v.account) } : {}),
          reference: v.reference,
          notes: v.notes,
          allocations: Object.entries(alloc)
            .filter(([, a]) => Number(a) > 0)
            .map(([id, a]) => ({ invoice: Number(id), amount: a })),
        }),
      }),
    onSuccess: () => {
      toast.success(`${k.verb} posted`);
      qc.invalidateQueries({ queryKey: ["list", k.endpoint] });
      qc.invalidateQueries({
        queryKey: ["list", kind === "supplier" ? "purchases/invoices" : "sales/invoices"],
      });
      qc.invalidateQueries({ queryKey: ["party-summary"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone();
    },
    onError: (e) => toast.error(e.message),
  });

  function submit(v: Values) {
    if (allocated > Number(v.amount) + 0.001) {
      toast.error(
        `Allocated ${formatAmount(allocated)} is more than the amount ${formatAmount(v.amount)}`,
      );
      return;
    }
    for (const inv of summary.data?.open_invoices ?? []) {
      if (Number(alloc[inv.id] || 0) > Number(inv.outstanding) + 0.001) {
        toast.error(`${inv.number}: more than the outstanding ${formatAmount(inv.outstanding)}`);
        return;
      }
    }
    save.mutate(v);
  }

  return (
    <form onSubmit={handleSubmit(submit)} className="space-y-4" noValidate>
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField label={`${k.partyLabel} *`} error={errors.party?.message}>
          <Select {...register("party")}>
            <option value="">Select…</option>
            {parties.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label="Date *" htmlFor="date" error={errors.date?.message}>
          <Input id="date" type="date" {...register("date")} />
          <BsHint value={watch("date")} />
        </FormField>
        <FormField label="Amount (NPR) *" htmlFor="amount" error={errors.amount?.message}>
          <Input id="amount" inputMode="decimal" {...register("amount")} />
        </FormField>
        <FormField label="Method">
          <Select {...register("method")}>
            <option value="cash">Cash</option>
            <option value="bank">Bank</option>
            <option value="cheque">Cheque</option>
          </Select>
        </FormField>
        <FormField
          label="Cash / bank account"
          hint="Default: cash account for cash, main bank otherwise"
        >
          <Select {...register("account")}>
            <option value="">Default</option>
            {accounts.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
        </FormField>
        <FormField label="Reference (cheque / txn no.)">
          <Input {...register("reference")} />
        </FormField>
      </div>

      {party && summary.data && (
        <section className="rounded-md border p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm">
            <span>
              {k.balanceLabel}:{" "}
              <b className="tabular-nums">NPR {formatAmount(summary.data.outstanding)}</b>
              {summary.data.credit_limit && Number(summary.data.credit_limit) > 0 && (
                <span className="ml-3 text-muted-foreground">
                  Credit limit {formatAmount(summary.data.credit_limit)}
                </span>
              )}
            </span>
            {summary.data.open_invoices.length > 0 && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={autoAllocate}
                disabled={amount <= 0}
              >
                Allocate oldest first
              </Button>
            )}
          </div>
          {summary.data.open_invoices.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No open invoices. The amount will be recorded as an advance.
            </p>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b text-left text-muted-foreground">
                <tr>
                  <th className="py-1.5 pr-2 font-medium">Invoice</th>
                  <th className="py-1.5 pr-2 font-medium">Date</th>
                  <th className="py-1.5 pr-2 font-medium">Due</th>
                  <th className="py-1.5 pr-2 text-right font-medium">Outstanding</th>
                  <th className="w-36 py-1.5 text-right font-medium">Pay now</th>
                </tr>
              </thead>
              <tbody>
                {summary.data.open_invoices.map((inv) => (
                  <tr key={inv.id} className="border-b last:border-0">
                    <td className="py-1.5 pr-2">{inv.number}</td>
                    <td className="py-1.5 pr-2">
                      <DateText value={inv.date} />
                    </td>
                    <td className="py-1.5 pr-2">
                      <DateText value={inv.due_date} />
                    </td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">
                      {formatAmount(inv.outstanding)}
                    </td>
                    <td className="py-1.5">
                      <Input
                        className="h-8 text-right"
                        inputMode="decimal"
                        aria-label={`Allocate to ${inv.number}`}
                        value={alloc[inv.id] ?? ""}
                        onChange={(e) => setAlloc((a) => ({ ...a, [inv.id]: e.target.value }))}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="mt-2 text-right text-sm text-muted-foreground">
            Allocated {formatAmount(allocated)} · Advance / unallocated{" "}
            <b className={amount - allocated < 0 ? "text-destructive" : undefined}>
              {formatAmount(amount - allocated)}
            </b>
          </p>
        </section>
      )}

      <FormField label="Notes">
        <Textarea {...register("notes")} />
      </FormField>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Posting…" : `Post ${k.verb.toLowerCase()}`}
        </Button>
      </div>
    </form>
  );
}
