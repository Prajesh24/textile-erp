"use client";

import type { ColumnDef } from "@tanstack/react-table";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { ContraForm } from "@/components/contra-form";
import { DateText } from "@/components/date-mode";
import { DocForm } from "@/components/doc-form";
import { ListPage } from "@/components/list-page";
import { LinesTable } from "@/components/lines-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { api } from "@/lib/api";
import { dateCol, moneyCol, textCol } from "@/lib/columns";
import { EXPENSE_FORM, JOURNAL_FORM } from "@/lib/accounting-forms";
import type { Row } from "@/lib/query";

type Kind = "journal" | "expense" | "contra";
const TITLES: Record<Kind, string> = {
  journal: "New journal voucher",
  expense: "New expense voucher",
  contra: "New contra voucher",
};

export default function JournalsPage() {
  const qc = useQueryClient();
  const [kind, setKind] = useState<Kind | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);
  const [reversing, setReversing] = useState(false);

  const detail = useQuery({
    queryKey: ["journal", openId],
    queryFn: () => api<Row>(`accounting/journals/${openId}/`),
    enabled: openId !== null,
  });
  const reverse = useMutation({
    mutationFn: () => api(`accounting/journals/${openId}/reverse/`, { method: "POST", body: "{}" }),
    onSuccess: () => {
      toast.success("Entry reversed");
      qc.invalidateQueries({ queryKey: ["list", "accounting/journals"] });
      qc.invalidateQueries({ queryKey: ["journal"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      setOpenId(null);
    },
    onError: (e) => toast.error(e.message),
  });

  const columns = useMemo<ColumnDef<Row>[]>(
    () => [
      {
        id: "number",
        header: "Voucher",
        enableSorting: true,
        cell: ({ row }) => (
          <button
            className="font-medium text-primary hover:underline"
            onClick={() => setOpenId(row.original.id)}
          >
            {String(row.original.number)}
          </button>
        ),
      },
      dateCol("date", "Date", { sort: true }),
      textCol("voucher_type", "Type"),
      textCol("narration", "Narration"),
      textCol("ref_no", "Reference"),
      moneyCol("total", "Amount", { sort: true }),
      textCol("flags", "", {
        render: (r) => (
          <>
            {Boolean(r.is_reversal) && <Badge variant="warning">reversal</Badge>}
            {Boolean(r.reversed) && <Badge variant="muted">reversed</Badge>}
          </>
        ),
      }),
    ],
    [],
  );

  const d = detail.data;
  return (
    <>
      <ListPage
        title="Vouchers and journals"
        description="Every posted voucher is permanent: mistakes are fixed by reversing, never by editing."
        endpoint="accounting/journals"
        columns={columns}
        searchHint="Search voucher, narration, reference…"
        filters={[
          {
            name: "voucher_type",
            label: "Types",
            type: "select",
            options: [
              "JOURNAL",
              "SALES",
              "CREDIT_NOTE",
              "PURCHASE",
              "RECEIPT",
              "PAYMENT",
              "CONTRA",
              "EXPENSE",
              "STOCK",
              "OPENING",
            ].map((t) => ({ value: t, label: t.replace("_", " ").toLowerCase() })),
          },
          {
            name: "account",
            label: "Accounts",
            type: "select",
            optionsFrom: {
              endpoint: "accounting/accounts",
              label: (r) => `${r.code} - ${r.name}`,
              params: { is_group: "false" },
            },
          },
          { name: "date_from", label: "From", type: "date" },
          { name: "date_to", label: "To", type: "date" },
        ]}
        actions={
          <>
            <Button variant="outline" onClick={() => setKind("contra")}>
              <Plus className="h-4 w-4" /> Contra
            </Button>
            <Button variant="outline" onClick={() => setKind("expense")}>
              <Plus className="h-4 w-4" /> Expense
            </Button>
            <Button onClick={() => setKind("journal")}>
              <Plus className="h-4 w-4" /> Journal
            </Button>
          </>
        }
      />
      <Dialog
        open={kind !== null}
        onClose={() => setKind(null)}
        title={kind ? TITLES[kind] : ""}
        wide
      >
        {kind === "journal" && <DocForm cfg={JOURNAL_FORM} onDone={() => setKind(null)} />}
        {kind === "expense" && <DocForm cfg={EXPENSE_FORM} onDone={() => setKind(null)} />}
        {kind === "contra" && <ContraForm onDone={() => setKind(null)} />}
      </Dialog>
      <Dialog
        open={openId !== null}
        onClose={() => setOpenId(null)}
        title={d ? String(d.number) : "Voucher"}
        wide
      >
        {d && (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
              <span>
                <span className="text-muted-foreground">Date: </span>
                <DateText value={String(d.date)} />
              </span>
              <span>
                <span className="text-muted-foreground">Type: </span>
                {String(d.voucher_type)}
              </span>
              {Boolean(d.ref_no) && (
                <span>
                  <span className="text-muted-foreground">Ref: </span>
                  {String(d.ref_no)}
                </span>
              )}
              {Boolean(d.reversed) && <Badge variant="muted">reversed</Badge>}
              {Boolean(d.is_reversal) && <Badge variant="warning">reversal</Badge>}
            </div>
            {Boolean(d.narration) && (
              <p className="text-sm text-muted-foreground">{String(d.narration)}</p>
            )}
            <LinesTable
              rows={d.lines as Row[]}
              cols={[
                { key: "account_code", label: "Code" },
                { key: "account_name", label: "Account" },
                { key: "party_name", label: "Party" },
                {
                  key: "debit",
                  label: "Debit",
                  kind: "money",
                  render: (r) =>
                    Number(r.debit)
                      ? Number(r.debit).toLocaleString("en-IN", { minimumFractionDigits: 2 })
                      : "",
                },
                {
                  key: "credit",
                  label: "Credit",
                  kind: "money",
                  render: (r) =>
                    Number(r.credit)
                      ? Number(r.credit).toLocaleString("en-IN", { minimumFractionDigits: 2 })
                      : "",
                },
              ]}
            />
            <div className="flex justify-end gap-2 border-t pt-4">
              {!d.is_reversal && !d.reversed && (
                <Button variant="destructive" onClick={() => setReversing(true)}>
                  Reverse entry
                </Button>
              )}
              <Button variant="outline" onClick={() => setOpenId(null)}>
                Close
              </Button>
            </div>
          </div>
        )}
      </Dialog>
      <ConfirmDialog
        open={reversing}
        onClose={() => setReversing(false)}
        title="Reverse this entry?"
        message="A mirror-image entry is posted today. The original stays in the books. Entries created by other documents (invoices, receipts…) should be cancelled from those documents instead."
        confirmLabel="Reverse"
        destructive
        onConfirm={async () => {
          await reverse.mutateAsync().catch(() => undefined);
        }}
      />
    </>
  );
}
