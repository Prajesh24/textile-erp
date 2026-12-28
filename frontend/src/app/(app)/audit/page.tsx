"use client";

import type { ColumnDef } from "@tanstack/react-table";
import { notFound } from "next/navigation";
import { DateText } from "@/components/date-mode";
import { ListPage } from "@/components/list-page";
import { useCan } from "@/components/session";
import { Badge } from "@/components/ui/badge";
import type { Row } from "@/lib/query";

const ACTION: Record<string, "success" | "default" | "danger" | "warning" | "muted"> = {
  create: "success",
  update: "default",
  cancel: "warning",
  delete: "danger",
  login: "muted",
  logout: "muted",
};

function summarize(changes: unknown): string {
  if (!changes || typeof changes !== "object") return "";
  return Object.entries(changes as Record<string, unknown>)
    .map(([k, v]) =>
      Array.isArray(v) ? `${k}: ${v[0] || "∅"} → ${v[1] || "∅"}` : `${k}: ${String(v)}`,
    )
    .join("; ");
}

const columns: ColumnDef<Row>[] = [
  {
    id: "timestamp",
    header: "When",
    enableSorting: true,
    cell: ({ row }) => (
      <span className="whitespace-nowrap">
        <DateText value={String(row.original.timestamp)} />{" "}
        {String(row.original.timestamp).slice(11, 16)}
      </span>
    ),
  },
  {
    id: "username",
    header: "User",
    enableSorting: false,
    cell: ({ row }) => String(row.original.username || "—"),
  },
  {
    id: "action",
    header: "Action",
    enableSorting: false,
    cell: ({ row }) => (
      <Badge variant={ACTION[String(row.original.action)] ?? "default"}>
        {String(row.original.action)}
      </Badge>
    ),
  },
  { id: "model_label", header: "Record type", accessorKey: "model_label", enableSorting: false },
  { id: "object_repr", header: "Record", accessorKey: "object_repr", enableSorting: false },
  {
    id: "changes",
    header: "Changes",
    enableSorting: false,
    cell: ({ row }) => {
      const text = summarize(row.original.changes);
      return (
        <span className="line-clamp-2 max-w-md text-xs text-muted-foreground" title={text}>
          {text || "—"}
        </span>
      );
    },
  },
  { id: "ip_address", header: "IP", accessorKey: "ip_address", enableSorting: false },
];

export default function AuditPage() {
  const allowed = useCan("audit");
  if (!allowed) notFound();
  return (
    <ListPage
      title="Audit log"
      description="Who created, changed, cancelled or signed in, and what changed. Entries cannot be edited or deleted."
      endpoint="core/audit-logs"
      columns={columns}
      searchHint="Search user, record…"
      pageSize={50}
      filters={[
        {
          name: "action",
          label: "Actions",
          type: "select",
          options: ["create", "update", "cancel", "delete", "login", "logout"].map((a) => ({
            value: a,
            label: a,
          })),
        },
        { name: "date_from", label: "From", type: "date" },
        { name: "date_to", label: "To", type: "date" },
      ]}
    />
  );
}
