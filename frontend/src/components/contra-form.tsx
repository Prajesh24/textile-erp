"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { BsHint } from "@/components/date-mode";
import { FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { useOptions } from "@/lib/query";

/** Contra: move money between cash and bank accounts. */
export function ContraForm({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const accounts = useOptions("accounting/accounts", (r) => `${r.code} - ${r.name}`, {
    is_cash_bank: "true",
  });
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [narration, setNarration] = useState("");

  const save = useMutation({
    mutationFn: () => {
      if (!from || !to) throw new Error("Choose both accounts.");
      if (from === to) throw new Error("Choose two different accounts.");
      if (!(Number(amount) > 0)) throw new Error("Enter an amount greater than zero.");
      return api("accounting/vouchers/contra/", {
        method: "POST",
        body: JSON.stringify({
          date,
          from_account: Number(from),
          to_account: Number(to),
          amount,
          narration,
        }),
      });
    },
    onSuccess: () => {
      toast.success("Contra voucher posted");
      qc.invalidateQueries({ queryKey: ["list", "accounting/journals"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone();
    },
    onError: (e) => toast.error(e.message),
  });
  const opts = accounts.options.map((o) => (
    <option key={o.value} value={o.value}>
      {o.label}
    </option>
  ));
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="From (money leaves) *">
          <Select aria-label="From account" value={from} onChange={(e) => setFrom(e.target.value)}>
            <option value="">Select…</option>
            {opts}
          </Select>
        </FormField>
        <FormField label="To (money arrives) *">
          <Select aria-label="To account" value={to} onChange={(e) => setTo(e.target.value)}>
            <option value="">Select…</option>
            {opts}
          </Select>
        </FormField>
        <FormField label="Amount (NPR) *">
          <Input
            aria-label="Amount"
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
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
      </div>
      <FormField label="Narration">
        <Input
          aria-label="Narration"
          value={narration}
          onChange={(e) => setNarration(e.target.value)}
          placeholder="e.g. Cash deposited to bank"
        />
      </FormField>
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button disabled={save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? "Posting…" : "Post contra"}
        </Button>
      </div>
    </div>
  );
}
