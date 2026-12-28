"use client";

import { useQuery } from "@tanstack/react-query";
import { Download, FileText, Printer } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { use, useState } from "react";
import { PageHeader } from "@/components/page-header";
import { ReportTable, type ReportData } from "@/components/report-table";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { exportUrl, qs, useOptions } from "@/lib/query";
import { findReport, type ReportFilter } from "@/lib/reports-config";

function SelectFilter({
  f,
  value,
  onChange,
}: {
  f: ReportFilter;
  value: string;
  onChange: (v: string) => void;
}) {
  const remote = useOptions(f.endpoint ?? null);
  const options = f.options ?? remote.options;
  return (
    <label className="flex flex-col gap-1 text-xs text-muted-foreground">
      {f.label}
      <Select
        className="w-44 text-foreground"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">All</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </Select>
    </label>
  );
}

function ItemFilter({
  type,
  id,
  onChange,
}: {
  type: string;
  id: string;
  onChange: (t: string, i: string) => void;
}) {
  const mats = useOptions(type === "raw_material" ? "masters/raw-materials" : null);
  const vars = useOptions(type === "variant" ? "masters/variants" : null);
  const options = type === "raw_material" ? mats.options : vars.options;
  return (
    <div className="flex gap-2">
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Item type
        <Select
          className="w-40 text-foreground"
          value={type}
          onChange={(e) => onChange(e.target.value, "")}
        >
          <option value="raw_material">Raw material</option>
          <option value="variant">Fabric</option>
        </Select>
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Item
        <Select
          className="w-56 text-foreground"
          value={id}
          onChange={(e) => onChange(type, e.target.value)}
        >
          <option value="">Select…</option>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      </label>
    </div>
  );
}

export default function ReportPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  const conf = findReport(slug);
  if (!conf) notFound();

  const [values, setValues] = useState<Record<string, string>>({
    item_type: "raw_material",
    item_id: "",
    ...Object.fromEntries(
      conf.filters.filter((f) => f.defaultValue).map((f) => [f.name, f.defaultValue!]),
    ),
  });
  const set = (k: string, v: string) => setValues((s) => ({ ...s, [k]: v }));
  const ready = (conf.required ?? []).every((k) => values[k]);
  const endpoint = `reports/${slug}`;

  const { data, isLoading, error } = useQuery({
    queryKey: ["report", slug, values],
    queryFn: () => api<ReportData>(`${endpoint}/${qs(values)}`),
    enabled: ready,
  });

  return (
    <div className="space-y-4">
      <PageHeader
        title={conf.title}
        description={data?.subtitle || conf.description}
        actions={
          <>
            <Button variant="outline" asChild>
              <Link href="/reports">All reports</Link>
            </Button>
            <Button variant="outline" onClick={() => window.print()}>
              <Printer className="h-4 w-4" /> Print
            </Button>
            <Button variant="outline" asChild>
              <a href={exportUrl(endpoint, values, "xlsx")}>
                <Download className="h-4 w-4" /> Excel
              </a>
            </Button>
            <Button variant="outline" asChild>
              <a href={exportUrl(endpoint, values, "pdf")}>
                <FileText className="h-4 w-4" /> PDF
              </a>
            </Button>
          </>
        }
      />
      {conf.filters.length > 0 && (
        <div className="no-print flex flex-wrap items-end gap-3">
          {conf.filters.map((f) =>
            f.type === "date" ? (
              <label key={f.name} className="flex flex-col gap-1 text-xs text-muted-foreground">
                {f.label}
                <Input
                  type="date"
                  className="w-40 text-foreground"
                  value={values[f.name] ?? ""}
                  onChange={(e) => set(f.name, e.target.value)}
                />
              </label>
            ) : f.type === "item" ? (
              <ItemFilter
                key={f.name}
                type={values.item_type}
                id={values.item_id}
                onChange={(t, i) => setValues((s) => ({ ...s, item_type: t, item_id: i }))}
              />
            ) : (
              <SelectFilter
                key={f.name}
                f={f}
                value={values[f.name] ?? ""}
                onChange={(v) => set(f.name, v)}
              />
            ),
          )}
        </div>
      )}
      {!ready && (
        <p className="text-sm text-muted-foreground">Choose an item to run this report.</p>
      )}
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {data && <ReportTable data={data} />}
    </div>
  );
}
