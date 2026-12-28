"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "./api";
import type { Paginated } from "./types";

export type Row = Record<string, unknown> & { id: number };
export type Params = Record<string, string | number | boolean | undefined | null>;

/** Build a query string, skipping empty values. */
export function qs(params: Params = {}): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/** URL of the Excel/PDF export for a list or report endpoint (served via the BFF proxy). */
export function exportUrl(endpoint: string, params: Params, kind: "xlsx" | "pdf" = "xlsx") {
  return `/proxy/${endpoint.replace(/^\/|\/$/g, "")}${qs({ ...params, export: kind })}`;
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function useList<T = Row>(endpoint: string, params: Params, enabled = true) {
  return useQuery({
    queryKey: ["list", endpoint, params],
    queryFn: () => api<Paginated<T>>(`${endpoint}/${qs(params)}`),
    enabled,
    placeholderData: (prev) => prev,
  });
}

export interface Option {
  value: string;
  label: string;
}

type LabelFn = (r: Row) => string;
const str = (v: unknown) => (v === null || v === undefined ? "" : String(v));
export const defaultLabel: LabelFn = (r) =>
  str(r.sku ?? r.code ?? "") && r.name
    ? `${str(r.sku ?? r.code)} - ${str(r.name)}`
    : str(r.name ?? r.sku ?? r.code ?? r.id);

/** Dropdown options from a list endpoint (all active rows, up to 1000). */
export function useOptions(
  endpoint: string | null,
  label: LabelFn = defaultLabel,
  extra: Params = {},
  valueKey?: string,
) {
  const q = useQuery({
    queryKey: ["options", endpoint, extra],
    queryFn: () =>
      api<Paginated<Row>>(`${endpoint}/${qs({ page_size: 1000, is_active: true, ...extra })}`),
    enabled: !!endpoint,
    staleTime: 60_000,
  });
  let options: Option[] = (q.data?.results ?? []).map((r) => ({
    value: String(valueKey ? r[valueKey] : r.id),
    label: label(r),
  }));
  if (valueKey) {
    // Filter on a column's value (not an id): one entry per distinct, non-empty value.
    const seen = new Set<string>();
    options = options.filter((o) => o.value !== "" && !seen.has(o.value) && !!seen.add(o.value));
  }
  return { options, isLoading: q.isLoading };
}
