"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef, SortingState } from "@tanstack/react-table";
import { Download, Pencil, Plus, Power } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useForm, type FieldValues } from "react-hook-form";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { BsHint, DateText } from "@/components/date-mode";
import { DataTable, Pager } from "@/components/data-table";
import { FormField } from "@/components/form-field";
import { PageHeader } from "@/components/page-header";
import { useUser } from "@/components/session";
import { AddYarnDialog } from "@/components/yarn-create-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import { buildSchema, toDefaults, toPayload } from "@/lib/form-schema";
import { canWrite, type FieldDef, type MasterConfig } from "@/lib/masters-config";
import { exportUrl, useDebounced, useList, useOptions, type Row } from "@/lib/query";

const NEW_OPTION = "__new__";

/** Small dialog to create a record from a name (and optional phone), used by "+ Add new…". */
function QuickCreate({
  endpoint,
  singular,
  onClose,
  onCreated,
}: {
  endpoint: string;
  singular: string;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const create = useMutation({
    mutationFn: () =>
      api<{ id: number }>(`${endpoint}/`, {
        method: "POST",
        body: JSON.stringify({ name: name.trim(), phone: phone.trim() }),
      }),
    onSuccess: async (r) => {
      toast.success(`${singular[0].toUpperCase()}${singular.slice(1)} added`);
      await qc.invalidateQueries({ queryKey: ["options"] });
      onCreated(String(r.id));
    },
    onError: (e) => toast.error(e.message),
  });
  return (
    <Dialog open onClose={onClose} title={`Add ${singular}`}>
      <div className="space-y-4">
        <FormField label="Name *" htmlFor="qc-name">
          <Input id="qc-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} />
        </FormField>
        <FormField label="Phone" htmlFor="qc-phone">
          <Input id="qc-phone" value={phone} onChange={(e) => setPhone(e.target.value)} />
        </FormField>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="button"
            disabled={!name.trim() || create.isPending}
            onClick={() => create.mutate()}
          >
            {create.isPending ? "Adding…" : `Add ${singular}`}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

export function FkSelect({
  field,
  onChange,
  ...rest
}: { field: FieldDef } & React.ComponentProps<typeof Select>) {
  const { options, isLoading } = useOptions(field.fk!.endpoint, field.fk!.label, field.fk!.params);
  const [creating, setCreating] = useState(false);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const el = useRef<HTMLSelectElement | null>(null);
  const create = field.fk!.create;

  // Once the new record shows up in the list, select it and tell the form.
  useEffect(() => {
    if (!pendingId || !el.current || !options.some((o) => o.value === pendingId)) return;
    el.current.value = pendingId;
    void onChange?.({ target: el.current, type: "change" } as React.ChangeEvent<HTMLSelectElement>);
    setPendingId(null);
  }, [pendingId, options, onChange]);
  return (
    <>
      <Select
        {...rest}
        disabled={isLoading}
        onChange={(e) => {
          if (create && e.target.value === NEW_OPTION) {
            el.current = e.target;
            e.target.value = "";
            setCreating(true);
          }
          void onChange?.(e);
        }}
      >
        <option value="">{isLoading ? "Loading…" : "Select…"}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
        {create && <option value={NEW_OPTION}>+ Add new {create.singular}…</option>}
      </Select>
      {creating && create?.kind === "yarn" && (
        <AddYarnDialog
          open
          onClose={() => setCreating(false)}
          onCreated={(id) => setPendingId(id)}
        />
      )}
      {creating && create && create.kind !== "yarn" && (
        <QuickCreate
          endpoint={field.fk!.endpoint}
          singular={create.singular}
          onClose={() => setCreating(false)}
          onCreated={(id) => {
            setCreating(false);
            setPendingId(id);
          }}
        />
      )}
    </>
  );
}

function RecordForm({ cfg, row, onDone }: { cfg: MasterConfig; row?: Row; onDone: () => void }) {
  const qc = useQueryClient();
  const schema = useMemo(() => buildSchema(cfg.fields), [cfg.fields]);
  const {
    register,
    handleSubmit,
    setError,
    watch,
    formState: { errors },
  } = useForm<FieldValues>({
    resolver: zodResolver(schema),
    defaultValues: toDefaults(cfg.fields, row),
  });

  const save = useMutation({
    mutationFn: (values: FieldValues) => {
      const body = JSON.stringify(toPayload(cfg.fields, values, !!row));
      return row
        ? api(`${cfg.endpoint}/${row.id}/`, { method: "PATCH", body })
        : api(`${cfg.endpoint}/`, { method: "POST", body });
    },
    onSuccess: () => {
      toast.success(
        `${cfg.singular[0].toUpperCase()}${cfg.singular.slice(1)} ${row ? "updated" : "created"}`,
      );
      qc.invalidateQueries({ queryKey: ["list", cfg.endpoint] });
      qc.invalidateQueries({ queryKey: ["options"] });
      onDone();
    },
    onError: (e) => {
      if (e instanceof ApiError && e.data && typeof e.data === "object") {
        let mapped = false;
        for (const [k, v] of Object.entries(e.data as Record<string, unknown>)) {
          if (cfg.fields.some((f) => f.name === k)) {
            setError(k, { message: Array.isArray(v) ? String(v[0]) : String(v) });
            mapped = true;
          }
        }
        if (mapped) return;
      }
      toast.error(e.message);
    },
  });

  return (
    <form onSubmit={handleSubmit((v) => save.mutate(v))} className="space-y-4" noValidate>
      <div className="grid gap-4 sm:grid-cols-2">
        {cfg.fields.map((f) => {
          const err = errors[f.name]?.message as string | undefined;
          if (f.type === "checkbox")
            return (
              <label key={f.name} className="flex items-center gap-2 pt-6 text-sm font-medium">
                <input type="checkbox" className="h-4 w-4" {...register(f.name)} /> {f.label}
              </label>
            );
          return (
            <div key={f.name} className={f.full ? "sm:col-span-2" : undefined}>
              <FormField
                label={`${f.label}${f.required ? " *" : ""}`}
                htmlFor={f.name}
                error={err}
                hint={f.hint}
              >
                {f.type === "textarea" ? (
                  <Textarea id={f.name} {...register(f.name)} />
                ) : f.type === "select" ? (
                  <Select id={f.name} {...register(f.name)}>
                    {f.options!.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </Select>
                ) : f.type === "fk" ? (
                  <FkSelect field={f} id={f.name} {...register(f.name)} />
                ) : (
                  <Input
                    id={f.name}
                    type={
                      f.type === "number"
                        ? "number"
                        : f.type === "email"
                          ? "email"
                          : f.type === "date"
                            ? "date"
                            : f.type === "password"
                              ? "password"
                              : "text"
                    }
                    autoComplete={f.type === "password" ? "new-password" : undefined}
                    step={f.step}
                    inputMode={f.type === "number" ? "decimal" : undefined}
                    {...register(f.name)}
                  />
                )}
                {f.type === "date" && <BsHint value={String(watch(f.name) ?? "")} />}
              </FormField>
            </div>
          );
        })}
      </div>
      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save"}
        </Button>
      </div>
    </form>
  );
}

export function MasterPage({ cfg }: { cfg: MasterConfig }) {
  const pageSize = cfg.pageSize ?? 25;
  const user = useUser();
  const qc = useQueryClient();
  const writable = canWrite(user.role, cfg);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [showInactive, setShowInactive] = useState(false);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [sorting, setSorting] = useState<SortingState>([]);
  const [editing, setEditing] = useState<Row | "new" | null>(null);
  const [toggling, setToggling] = useState<Row | null>(null);
  const debounced = useDebounced(search);

  const params = {
    page,
    page_size: pageSize,
    search: debounced,
    is_active: showInactive ? undefined : true,
    ordering: sorting[0] ? `${sorting[0].desc ? "-" : ""}${sorting[0].id}` : undefined,
    ...filters,
  };
  const { data, isLoading, error } = useList(cfg.endpoint, params);

  const columns = useMemo<ColumnDef<Row>[]>(() => {
    const cols: ColumnDef<Row>[] = cfg.columns.map((c) => ({
      id: c.sortKey ?? c.key,
      header: c.label,
      enableSorting: !!c.sortKey,
      meta: { align: c.align },
      accessorFn: (r) => r[c.key],
      cell: ({ row }) => {
        const v = c.render ? c.render(row.original) : row.original[c.key];
        if (c.kind === "date") return <DateText value={v as string} />;
        return v === null || v === undefined || v === "" ? "—" : String(v);
      },
    }));
    cols.push({
      id: "status",
      header: "Status",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.is_active ? (
          <Badge variant="success">Active</Badge>
        ) : (
          <Badge variant="muted">Inactive</Badge>
        ),
    });
    if (writable)
      cols.push({
        id: "actions",
        header: "",
        enableSorting: false,
        cell: ({ row }) => (
          <div className="flex justify-end gap-1">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setEditing(row.original)}
              aria-label="Edit"
            >
              <Pencil className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setToggling(row.original)}
              aria-label={row.original.is_active ? "Deactivate" : "Reactivate"}
            >
              <Power className="h-4 w-4" />
            </Button>
          </div>
        ),
      });
    return cols;
  }, [cfg, writable]);

  async function toggleActive(row: Row) {
    if (row.is_active && cfg.deactivateVia === "patch")
      await api(`${cfg.endpoint}/${row.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: false }),
      });
    else if (row.is_active) await api(`${cfg.endpoint}/${row.id}/`, { method: "DELETE" });
    else
      await api(`${cfg.endpoint}/${row.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: true }),
      });
    toast.success(row.is_active ? "Deactivated" : "Reactivated");
    qc.invalidateQueries({ queryKey: ["list", cfg.endpoint] });
    qc.invalidateQueries({ queryKey: ["options"] });
  }

  const { page: _p, page_size: _s, ...exportParams } = params;
  void _p;
  void _s;

  return (
    <div>
      <PageHeader
        title={cfg.title}
        actions={
          <>
            <Button variant="outline" asChild>
              <a href={exportUrl(cfg.endpoint, exportParams)}>
                <Download className="h-4 w-4" /> Excel
              </a>
            </Button>
            {writable && (
              <Button onClick={() => setEditing("new")}>
                <Plus className="h-4 w-4" /> New {cfg.singular}
              </Button>
            )}
          </>
        }
      />
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Input
          className="max-w-xs"
          placeholder={cfg.searchHint}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          aria-label="Search"
        />
        {cfg.filters?.map((f) => (
          <Select
            key={f.name}
            className="w-44"
            aria-label={f.label}
            value={filters[f.name] ?? ""}
            onChange={(e) => {
              setFilters((s) => ({ ...s, [f.name]: e.target.value }));
              setPage(1);
            }}
          >
            <option value="">All {f.label.toLowerCase()}s</option>
            {f.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
        ))}
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={showInactive}
            onChange={(e) => {
              setShowInactive(e.target.checked);
              setPage(1);
            }}
          />
          Show inactive
        </label>
      </div>
      <DataTable
        columns={columns}
        data={data?.results ?? []}
        loading={isLoading}
        error={error?.message}
        sorting={sorting}
        onSortingChange={(s) => {
          setSorting(s);
          setPage(1);
        }}
      />
      <Pager page={page} pageSize={pageSize} count={data?.count ?? 0} onPage={setPage} />

      <Dialog
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing === "new" ? `New ${cfg.singular}` : `Edit ${cfg.singular}`}
        wide
      >
        {editing !== null && (
          <RecordForm
            cfg={cfg}
            row={editing === "new" ? undefined : editing}
            onDone={() => setEditing(null)}
          />
        )}
      </Dialog>
      <ConfirmDialog
        open={toggling !== null}
        onClose={() => setToggling(null)}
        title={toggling?.is_active ? "Deactivate record?" : "Reactivate record?"}
        message={
          toggling?.is_active
            ? "It will be hidden from new transactions. History is kept and you can reactivate it later."
            : "It will be available for new transactions again."
        }
        confirmLabel={toggling?.is_active ? "Deactivate" : "Reactivate"}
        destructive={!!toggling?.is_active}
        onConfirm={async () => {
          if (toggling) await toggleActive(toggling);
        }}
      />
    </div>
  );
}
