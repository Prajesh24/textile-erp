import { DateText } from "@/components/date-mode";
import { formatAmount, formatMeters } from "@/lib/format";
import type { Row } from "@/lib/query";
import { cn } from "@/lib/utils";

export interface ViewCol {
  key: string;
  label: string;
  kind?: "money" | "qty" | "text" | "date" | "int";
  render?: (r: Row) => React.ReactNode;
}

/** Compact read-only table for the lines of a document in its detail dialog. */
export function LinesTable({
  rows,
  cols,
  empty = "No lines.",
}: {
  rows: Row[];
  cols: ViewCol[];
  empty?: string;
}) {
  const right = (k?: string) => k === "money" || k === "qty" || k === "int";
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="border-b text-left text-muted-foreground">
          <tr>
            {cols.map((c) => (
              <th
                key={c.key}
                className={cn("py-2 pr-3 font-medium", right(c.kind) && "text-right")}
              >
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={cols.length} className="py-3 text-muted-foreground">
                {empty}
              </td>
            </tr>
          )}
          {rows.map((r, i) => (
            <tr key={String(r.id ?? i)} className="border-b last:border-0">
              {cols.map((c) => {
                const v = r[c.key];
                const text =
                  c.render?.(r) ??
                  (v === null || v === undefined || v === "" ? (
                    "—"
                  ) : c.kind === "money" ? (
                    formatAmount(String(v))
                  ) : c.kind === "qty" ? (
                    formatMeters(String(v))
                  ) : c.kind === "date" ? (
                    <DateText value={String(v)} />
                  ) : (
                    String(v)
                  ));
                return (
                  <td
                    key={c.key}
                    className={cn("py-1.5 pr-3", right(c.kind) && "text-right tabular-nums")}
                  >
                    {text}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
