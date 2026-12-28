"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { BsHint, DateText } from "@/components/date-mode";
import { PageHeader } from "@/components/page-header";
import { useUser } from "@/components/session";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import type { Row } from "@/lib/query";

interface Lock {
  locked_until: string | null;
}

export default function PeriodPage() {
  const user = useUser();
  const isAdmin = user.role === "admin";
  const qc = useQueryClient();
  const lock = useQuery({
    queryKey: ["period-lock"],
    queryFn: () => api<Lock>("accounting/period-lock/"),
  });
  const years = useQuery({
    queryKey: ["fiscal-years"],
    queryFn: () => api<Row[]>("core/fiscal-years/"),
  });
  const [until, setUntil] = useState<string | null>(null);
  const [openingDate, setOpeningDate] = useState(new Date().toISOString().slice(0, 10));
  const [confirm, setConfirm] = useState<null | {
    id: number;
    op: "close" | "reopen";
    label: string;
  }>(null);
  const [postOpenings, setPostOpenings] = useState(false);
  const value = until ?? lock.data?.locked_until ?? "";

  const saveLock = useMutation({
    mutationFn: (v: string | null) =>
      api("accounting/period-lock/", {
        method: "PUT",
        body: JSON.stringify({ locked_until: v || null }),
      }),
    onSuccess: () => {
      toast.success("Period lock updated");
      setUntil(null);
      qc.invalidateQueries({ queryKey: ["period-lock"] });
    },
    onError: (e) => toast.error(e.message),
  });
  const closeYear = useMutation({
    mutationFn: ({ id, op }: { id: number; op: string }) =>
      api(`accounting/fiscal-years/${id}/${op}/`, { method: "POST", body: "{}" }),
    onSuccess: () => {
      toast.success("Fiscal year updated");
      qc.invalidateQueries({ queryKey: ["fiscal-years"] });
    },
    onError: (e) => toast.error(e.message),
  });
  const openings = useMutation({
    mutationFn: () =>
      api<{ customers: number; suppliers: number }>("accounting/party-openings/", {
        method: "POST",
        body: JSON.stringify({ date: openingDate }),
      }),
    onSuccess: (r) =>
      toast.success(`Posted opening balances: ${r.customers} customers, ${r.suppliers} suppliers`),
    onError: (e) => toast.error(e.message),
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Period lock and year end"
        description="Nothing can be posted on or before the lock date, or into a closed fiscal year."
      />
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Period lock</CardTitle>
          <CardDescription>
            Currently{" "}
            {lock.data?.locked_until ? (
              <>
                locked up to{" "}
                <b>
                  <DateText value={lock.data.locked_until} />
                </b>
              </>
            ) : (
              "open: no lock"
            )}
            .{!isAdmin && " Only an Admin can change it."}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap items-end gap-3">
          <div>
            <Input
              type="date"
              aria-label="Lock date"
              className="w-44"
              value={value}
              disabled={!isAdmin}
              onChange={(e) => setUntil(e.target.value)}
            />
            <BsHint value={value} />
          </div>
          {isAdmin && (
            <>
              <Button disabled={saveLock.isPending} onClick={() => saveLock.mutate(value)}>
                Lock up to this date
              </Button>
              <Button
                variant="outline"
                disabled={saveLock.isPending || !lock.data?.locked_until}
                onClick={() => saveLock.mutate(null)}
              >
                Remove lock
              </Button>
            </>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Fiscal years</CardTitle>
          <CardDescription>
            Shrawan 1 to the end of Ashadh. A year can be closed only after it has ended.
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          <table className="w-full text-sm">
            <thead className="border-y bg-muted/50 text-left text-muted-foreground">
              <tr>
                <th className="px-4 py-2 font-medium">Year</th>
                <th className="px-4 py-2 font-medium">From</th>
                <th className="px-4 py-2 font-medium">To</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2" />
              </tr>
            </thead>
            <tbody>
              {years.data?.map((y) => (
                <tr key={String(y.id)} className="border-b last:border-0">
                  <td className="px-4 py-2 font-medium">{String(y.label)}</td>
                  <td className="px-4 py-2">
                    <DateText value={String(y.start_date)} />
                  </td>
                  <td className="px-4 py-2">
                    <DateText value={String(y.end_date)} />
                  </td>
                  <td className="px-4 py-2">
                    {y.is_closed ? (
                      <Badge variant="muted">closed</Badge>
                    ) : y.is_current ? (
                      <Badge variant="success">current</Badge>
                    ) : (
                      <Badge>open</Badge>
                    )}
                  </td>
                  <td className="px-4 py-2 text-right">
                    {isAdmin && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          setConfirm({
                            id: Number(y.id),
                            op: y.is_closed ? "reopen" : "close",
                            label: String(y.label),
                          })
                        }
                      >
                        {y.is_closed ? "Reopen" : "Close year"}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Opening balances of customers and suppliers</CardTitle>
          <CardDescription>
            Posts the opening balance stored on each customer and supplier into the books (Dr/Cr
            Opening Balance Equity). Each party is posted once.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap items-end gap-3">
          <div>
            <Input
              type="date"
              aria-label="Opening date"
              className="w-44"
              value={openingDate}
              onChange={(e) => setOpeningDate(e.target.value)}
            />
            <BsHint value={openingDate} />
          </div>
          <Button
            variant="outline"
            disabled={openings.isPending}
            onClick={() => setPostOpenings(true)}
          >
            Post opening balances
          </Button>
        </CardContent>
      </Card>

      <ConfirmDialog
        open={confirm !== null}
        onClose={() => setConfirm(null)}
        title={`${confirm?.op === "close" ? "Close" : "Reopen"} fiscal year ${confirm?.label ?? ""}?`}
        message={
          confirm?.op === "close"
            ? "No more postings or document numbers will be allowed in this year."
            : "Postings into this year become possible again."
        }
        confirmLabel={confirm?.op === "close" ? "Close year" : "Reopen"}
        destructive={confirm?.op === "close"}
        onConfirm={async () => {
          if (confirm)
            await closeYear.mutateAsync({ id: confirm.id, op: confirm.op }).catch(() => undefined);
        }}
      />
      <ConfirmDialog
        open={postOpenings}
        onClose={() => setPostOpenings(false)}
        title="Post opening balances?"
        message="Customers' and suppliers' master opening balances are posted into the books once. This cannot be undone except by reversing the entries."
        confirmLabel="Post"
        onConfirm={async () => {
          await openings.mutateAsync().catch(() => undefined);
        }}
      />
    </div>
  );
}
