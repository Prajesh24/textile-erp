import type { ColumnDef } from "@tanstack/react-table";
import { DateText } from "@/components/date-mode";
import { formatAmount, formatMeters } from "./format";
import type { Row } from "./query";

interface Opts {
  /** Row key if it differs from the column id. */
  key?: string;
  sort?: boolean;
  render?: (r: Row) => React.ReactNode;
}

const val = (r: Row, id: string, o: Opts) => r[o.key ?? id];

export const textCol = (id: string, header: string, o: Opts = {}): ColumnDef<Row> => ({
  id,
  header,
  enableSorting: !!o.sort,
  cell: ({ row }) => {
    if (o.render) return o.render(row.original);
    const v = val(row.original, id, o);
    return v === null || v === undefined || v === "" ? "—" : String(v);
  },
});

export const dateCol = (id: string, header: string, o: Opts = {}): ColumnDef<Row> => ({
  id,
  header,
  enableSorting: !!o.sort,
  cell: ({ row }) => <DateText value={val(row.original, id, o) as string | null} />,
});

export const moneyCol = (id: string, header: string, o: Opts = {}): ColumnDef<Row> => ({
  id,
  header,
  meta: { align: "right" },
  enableSorting: !!o.sort,
  cell: ({ row }) => {
    const v = val(row.original, id, o);
    return v === null || v === undefined || v === "" ? "—" : formatAmount(String(v));
  },
});

export const qtyCol = (id: string, header: string, o: Opts = {}): ColumnDef<Row> => ({
  id,
  header,
  meta: { align: "right" },
  enableSorting: !!o.sort,
  cell: ({ row }) => {
    const v = val(row.original, id, o);
    return v === null || v === undefined || v === "" ? "—" : formatMeters(String(v));
  },
});
