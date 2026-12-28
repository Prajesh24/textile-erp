"use client";

import { DateText } from "@/components/date-mode";
import { formatAmount } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface ReportData {
  title: string;
  subtitle: string;
  columns: { key: string; label: string; kind: "text" | "money" | "qty" | "int" | "date" }[];
  rows: Record<string, unknown>[];
  totals: Record<string, unknown>;
}

const qtyFmt = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 0,
  maximumFractionDigits: 3,
});

export function formatCell(kind: ReportData["columns"][number]["kind"], v: unknown): string {
  if (v === null || v === undefined || v === "") return "";
  switch (kind) {
    case "money":
      return formatAmount(String(v));
    case "qty":
      return qtyFmt.format(Number(v));
    case "int":
      return String(Number(v));
    default:
      return String(v);
  }
}

export function ReportTable({ data }: { data: ReportData }) {
  const right = (k: string) => k !== "text" && k !== "date";
  return (
    <div className="overflow-x-auto rounded-lg border bg-card">
      <table className="w-full text-sm">
        <thead className="border-b bg-muted/50 text-left text-muted-foreground">
          <tr>
            {data.columns.map((c) => (
              <th
                key={c.key}
                className={cn(
                  "whitespace-nowrap px-3 py-2.5 font-medium",
                  right(c.kind) && "text-right",
                )}
              >
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.length === 0 && (
            <tr>
              <td
                colSpan={data.columns.length}
                className="px-3 py-6 text-center text-muted-foreground"
              >
                No data for these filters.
              </td>
            </tr>
          )}
          {data.rows.map((r, i) => (
            <tr
              key={i}
              className={cn(
                "border-b last:border-0 hover:bg-muted/30",
                r._style === "section" && "bg-muted/40 font-semibold",
                r._style === "total" && "border-t-2 bg-muted/20 font-semibold",
              )}
            >
              {data.columns.map((c) => (
                <td
                  key={c.key}
                  className={cn("px-3 py-2", right(c.kind) && "text-right tabular-nums")}
                >
                  {c.kind === "date" && r[c.key] ? (
                    <DateText value={String(r[c.key])} />
                  ) : (
                    formatCell(c.kind, r[c.key])
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        {Object.keys(data.totals).length > 0 && (
          <tfoot className="border-t bg-muted/50 font-medium">
            <tr>
              {data.columns.map((c, i) => (
                <td
                  key={c.key}
                  className={cn("px-3 py-2", right(c.kind) && "text-right tabular-nums")}
                >
                  {i === 0 ? "Total" : formatCell(c.kind, data.totals[c.key])}
                </td>
              ))}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}
