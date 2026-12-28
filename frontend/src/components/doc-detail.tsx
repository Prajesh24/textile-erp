"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import type { Row } from "@/lib/query";

export interface DocAction {
  key: string; // API action name, e.g. "approve"
  label: string;
  confirm: string;
  destructive?: boolean;
  askReason?: boolean;
}

const STATUS_VARIANT: Record<string, "success" | "warning" | "danger" | "muted" | "default"> = {
  pending: "warning",
  draft: "warning",
  approved: "success",
  posted: "success",
  confirmed: "success",
  rejected: "danger",
  cancelled: "muted",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge variant={STATUS_VARIANT[status] ?? "default"}>{status}</Badge>;
}

/** Read-only view of a stock document with its state-change actions. */
export function DocDetail({
  endpoint,
  doc,
  facts,
  actions,
  onEdit,
  onClose,
  body,
  extra,
}: {
  endpoint: string;
  doc: Row;
  facts: [string, React.ReactNode][];
  actions: DocAction[];
  onEdit?: () => void;
  onClose: () => void;
  /** Replaces the default lines table. */
  body?: React.ReactNode;
  /** Extra buttons (e.g. Print) shown before the actions. */
  extra?: React.ReactNode;
}) {
  const qc = useQueryClient();
  const [pending, setPending] = useState<DocAction | null>(null);
  const [reason, setReason] = useState("");

  const run = useMutation({
    mutationFn: (a: DocAction) =>
      api(`${endpoint}/${doc.id}/${a.key}/`, {
        method: "POST",
        body: JSON.stringify(a.askReason ? { reason } : {}),
      }),
    onSuccess: (data, a) => {
      toast.success(`${a.label} done`);
      const warnings = (data as { warnings?: string[] } | undefined)?.warnings;
      warnings?.forEach((w) => toast.warning(w, { duration: 10000 }));
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["list", endpoint] });
      qc.invalidateQueries({ queryKey: ["report"] });
      qc.invalidateQueries({ queryKey: ["options"] });
      onClose();
    },
    onError: (e) => toast.error(e.message),
  });

  const lines = (doc.lines as Row[]) ?? [];
  return (
    <Dialog open onClose={onClose} title={`${doc.number}`} wide>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-sm">
          <StatusBadge status={String(doc.status)} />
          {facts.map(([k, v]) => (
            <span key={k}>
              <span className="text-muted-foreground">{k}: </span>
              {v || "—"}
            </span>
          ))}
        </div>
        {body ?? (
          <table className="w-full text-sm">
            <thead className="border-b text-left text-muted-foreground">
              <tr>
                <th className="py-2 pr-3 font-medium">Item</th>
                <th className="py-2 pr-3 text-right font-medium">Quantity</th>
                <th className="py-2 text-right font-medium">Rate</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={String(l.id)} className="border-b last:border-0">
                  <td className="py-2 pr-3">
                    {l.roll_no ? `Roll ${l.roll_no}` : String(l.raw_material_name ?? "")}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums">
                    {l.roll_no
                      ? "whole roll"
                      : Number(l.qty_change ?? l.qty).toLocaleString("en-IN")}
                  </td>
                  <td className="py-2 text-right tabular-nums">
                    {l.rate ? Number(l.rate).toLocaleString("en-IN") : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {Boolean(doc.rejection_reason) && (
          <p className="text-sm text-destructive">Rejected: {String(doc.rejection_reason)}</p>
        )}
        {Boolean(doc.notes) && <p className="text-sm text-muted-foreground">{String(doc.notes)}</p>}
        <div className="flex flex-wrap justify-end gap-2 border-t pt-4">
          {extra}
          {onEdit && (
            <Button variant="outline" onClick={onEdit}>
              Edit
            </Button>
          )}
          {actions.map((a) => (
            <Button
              key={a.key}
              variant={a.destructive ? "destructive" : "default"}
              onClick={() => {
                setReason("");
                setPending(a);
              }}
            >
              {a.label}
            </Button>
          ))}
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
      <ConfirmDialog
        open={pending !== null}
        onClose={() => setPending(null)}
        title={`${pending?.label ?? ""} ${doc.number}?`}
        message={pending?.confirm ?? ""}
        confirmLabel={pending?.label}
        destructive={pending?.destructive}
        onConfirm={async () => {
          if (pending) await run.mutateAsync(pending).catch(() => undefined);
        }}
      >
        {pending?.askReason && (
          <div className="mt-4 space-y-1.5">
            <label className="text-sm font-medium" htmlFor="reason">
              Reason (optional)
            </label>
            <Input id="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
        )}
      </ConfirmDialog>
    </Dialog>
  );
}
