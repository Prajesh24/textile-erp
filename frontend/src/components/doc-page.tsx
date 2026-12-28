"use client";

import type { ColumnDef } from "@tanstack/react-table";
import { Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { DocDetail, StatusBadge, type DocAction } from "@/components/doc-detail";
import { DocForm, type DocFormConfig } from "@/components/doc-form";
import { ListPage, type FilterDef } from "@/components/list-page";
import { useUser } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import type { Row } from "@/lib/query";
import type { Role, User } from "@/lib/types";

export interface DocPageProps {
  title: string;
  description?: string;
  endpoint: string;
  singular: string;
  /** Columns between the document number and the status badge. */
  columns: ColumnDef<Row>[];
  filters?: FilterDef[];
  searchHint?: string;
  /** Generic header + lines form; omit when `renderForm` is given. */
  form?: DocFormConfig;
  /** Custom create/edit form (roll pickers, allocations...). */
  renderForm?: (props: { initial?: Row; onDone: () => void }) => React.ReactNode;
  /** Roles allowed to create (besides Admin). Omit for everyone with access. */
  createRoles?: Role[];
  newLabel?: string;
  actionsFor?: (doc: Row, user: User) => DocAction[];
  /** Statuses in which the document may still be edited. */
  editableStatus?: string[];
  facts: (doc: Row) => [string, React.ReactNode][];
  body?: (doc: Row) => React.ReactNode;
  extra?: (doc: Row) => React.ReactNode;
  wideForm?: boolean;
}

/** List + create/edit dialog + detail dialog with state-change actions, driven by config. */
export function DocPage(p: DocPageProps) {
  const user = useUser();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Row | null>(null);
  const [selected, setSelected] = useState<Row | null>(null);

  const columns = useMemo<ColumnDef<Row>[]>(
    () => [
      {
        id: "number",
        header: "Number",
        enableSorting: true,
        cell: ({ row }) => (
          <button
            className="font-medium text-primary hover:underline"
            onClick={() => setSelected(row.original)}
          >
            {String(row.original.number)}
          </button>
        ),
      },
      ...p.columns,
      {
        id: "status",
        header: "Status",
        enableSorting: false,
        cell: ({ row }) => <StatusBadge status={String(row.original.status)} />,
      },
    ],
    [p.columns],
  );

  const canCreate =
    (!!p.form || !!p.renderForm) &&
    (!p.createRoles || user.role === "admin" || p.createRoles.includes(user.role));
  const close = () => {
    setCreating(false);
    setEditing(null);
  };
  const canEdit = (d: Row) =>
    canCreate && (p.editableStatus ?? []).includes(String(d.status)) && !!(p.form || p.renderForm);

  return (
    <>
      <ListPage
        title={p.title}
        description={p.description}
        endpoint={p.endpoint}
        columns={columns}
        filters={p.filters}
        searchHint={p.searchHint ?? "Search…"}
        actions={
          canCreate && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" /> {p.newLabel ?? `New ${p.singular}`}
            </Button>
          )
        }
      />
      <Dialog
        open={creating || editing !== null}
        onClose={close}
        title={editing ? `Edit ${editing.number}` : `New ${p.singular}`}
        wide={p.wideForm ?? true}
      >
        {(creating || editing) &&
          (p.renderForm ? (
            p.renderForm({ initial: editing ?? undefined, onDone: close })
          ) : (
            <DocForm cfg={p.form!} initial={editing ?? undefined} onDone={close} />
          ))}
      </Dialog>
      {selected && (
        <DocDetail
          endpoint={p.endpoint}
          doc={selected}
          onClose={() => setSelected(null)}
          onEdit={
            canEdit(selected)
              ? () => {
                  setEditing(selected);
                  setSelected(null);
                }
              : undefined
          }
          actions={p.actionsFor?.(selected, user) ?? []}
          facts={p.facts(selected)}
          body={p.body?.(selected)}
          extra={p.extra?.(selected)}
        />
      )}
    </>
  );
}
