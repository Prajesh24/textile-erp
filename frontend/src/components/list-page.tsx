"use client";

import type { ColumnDef, SortingState } from "@tanstack/react-table";
import { Download } from "lucide-react";
import { useState } from "react";
import { DataTable, Pager } from "@/components/data-table";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { exportUrl, useDebounced, useList, useOptions, type Option, type Row } from "@/lib/query";

export interface FilterDef {
  name: string;
  label: string;
  type: "select" | "date";
  options?: Option[];
  optionsFrom?: {
    endpoint: string;
    label?: (r: Row) => string;
    params?: Record<string, string>;
    /** Use this column's value (not the id) as the filter value, de-duplicated. */
    valueKey?: string;
  };
  defaultValue?: string;
}

function FilterControl({
  f,
  value,
  onChange,
}: {
  f: FilterDef;
  value: string;
  onChange: (v: string) => void;
}) {
  const remote = useOptions(
    f.optionsFrom?.endpoint ?? null,
    f.optionsFrom?.label,
    f.optionsFrom?.params,
    f.optionsFrom?.valueKey,
  );
  if (f.type === "date")
    return (
      <label className="flex items-center gap-2 text-sm text-muted-foreground">
        {f.label}
        <Input
          type="date"
          className="w-40"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
      </label>
    );
  const options = f.options ?? remote.options;
  return (
    <Select
      className="w-48"
      aria-label={f.label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">All {f.label.toLowerCase()}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </Select>
  );
}

interface ListPageProps<T extends Row> {
  title: string;
  description?: string;
  endpoint: string;
  columns: ColumnDef<T>[];
  filters?: FilterDef[];
  searchHint?: string;
  actions?: React.ReactNode;
  pageSize?: number;
  /** Extra fixed query params (e.g. ordering default). */
  baseParams?: Record<string, string>;
  refreshKey?: number;
}

/** Server-paged, filterable, sortable, Excel-exportable list. */
export function ListPage<T extends Row>({
  title,
  description,
  endpoint,
  columns,
  filters = [],
  searchHint = "Search…",
  actions,
  pageSize = 25,
  baseParams,
}: ListPageProps<T>) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [sorting, setSorting] = useState<SortingState>([]);
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(filters.map((f) => [f.name, f.defaultValue ?? ""])),
  );
  const debounced = useDebounced(search);

  const filterParams = { ...baseParams, search: debounced, ...values };
  const ordering = sorting[0] ? `${sorting[0].desc ? "-" : ""}${sorting[0].id}` : undefined;
  const { data, isLoading, error } = useList<T>(endpoint, {
    ...filterParams,
    ordering,
    page,
    page_size: pageSize,
  });

  return (
    <div>
      <PageHeader
        title={title}
        description={description}
        actions={
          <>
            <Button variant="outline" asChild>
              <a href={exportUrl(endpoint, { ...filterParams, ordering })}>
                <Download className="h-4 w-4" /> Excel
              </a>
            </Button>
            {actions}
          </>
        }
      />
      <div className="no-print mb-3 flex flex-wrap items-center gap-3">
        <Input
          className="max-w-xs"
          placeholder={searchHint}
          value={search}
          aria-label="Search"
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
        />
        {filters.map((f) => (
          <FilterControl
            key={f.name}
            f={f}
            value={values[f.name]}
            onChange={(v) => {
              setValues((s) => ({ ...s, [f.name]: v }));
              setPage(1);
            }}
          />
        ))}
      </div>
      <DataTable
        columns={columns}
        data={(data?.results ?? []) as T[]}
        loading={isLoading}
        error={error?.message}
        sorting={sorting}
        onSortingChange={(s) => {
          setSorting(s);
          setPage(1);
        }}
      />
      <Pager page={page} pageSize={pageSize} count={data?.count ?? 0} onPage={setPage} />
    </div>
  );
}
