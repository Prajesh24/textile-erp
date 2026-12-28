"use client";

import { useState } from "react";
import { DateText } from "@/components/date-mode";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { formatMeters } from "@/lib/format";
import { useDebounced, useList, useOptions, type Row } from "@/lib/query";

export type PickedRoll = Row & {
  roll_no: string;
  variant: number;
  variant_sku: string;
  variant_name?: string;
  length_m: string;
};

/** Searchable picker of sellable rolls: roll no., quality, color, length, grade. */
export function RollPicker({
  open,
  onClose,
  excludeIds,
  onPick,
}: {
  open: boolean;
  onClose: () => void;
  /** Rolls already chosen elsewhere (hidden from the list). */
  excludeIds: number[];
  onPick: (rolls: PickedRoll[]) => void;
}) {
  const [search, setSearch] = useState("");
  const [quality, setQuality] = useState("");
  const [color, setColor] = useState("");
  const [grade, setGrade] = useState("");
  const [page, setPage] = useState(1);
  const [chosen, setChosen] = useState<Record<number, PickedRoll>>({});
  const debounced = useDebounced(search);
  const qualities = useOptions("masters/qualities", (r) => String(r.name));
  const colors = useOptions("masters/colors", (r) => String(r.name));

  const { data, isLoading } = useList<PickedRoll>(
    "sales/available-rolls",
    {
      search: debounced,
      variant__quality: quality,
      variant__color: color,
      grade,
      page,
      page_size: 15,
    },
    open,
  );
  const rows = (data?.results ?? []).filter((r) => !excludeIds.includes(r.id));
  const total = Object.values(chosen).reduce((s, r) => s + Number(r.length_m), 0);
  const pages = Math.max(1, Math.ceil((data?.count ?? 0) / 15));

  function toggle(r: PickedRoll) {
    setChosen((c) => {
      const next = { ...c };
      if (next[r.id]) delete next[r.id];
      else next[r.id] = r;
      return next;
    });
  }
  function finish() {
    onPick(Object.values(chosen));
    setChosen({});
    onClose();
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Select rolls"
      description="Only rolls in stock are listed."
      wide
    >
      <div className="mb-3 flex flex-wrap gap-2">
        <Input
          className="w-56"
          placeholder="Search roll no., SKU…"
          aria-label="Search rolls"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
        />
        <Select
          className="w-44"
          aria-label="Quality"
          value={quality}
          onChange={(e) => {
            setQuality(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All qualities</option>
          {qualities.options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
        <Select
          className="w-40"
          aria-label="Color"
          value={color}
          onChange={(e) => {
            setColor(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All colors</option>
          {colors.options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
        <Select
          className="w-32"
          aria-label="Grade"
          value={grade}
          onChange={(e) => {
            setGrade(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All grades</option>
          <option value="A">A</option>
          <option value="B">B</option>
          <option value="REJECT">Reject</option>
        </Select>
      </div>
      <div className="overflow-x-auto rounded-md border">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/50 text-left text-muted-foreground">
            <tr>
              <th className="w-10 px-3 py-2" />
              <th className="px-3 py-2 font-medium">Roll no.</th>
              <th className="px-3 py-2 font-medium">Quality</th>
              <th className="px-3 py-2 font-medium">Color</th>
              <th className="px-3 py-2 text-right font-medium">Length (m)</th>
              <th className="px-3 py-2 font-medium">Grade</th>
              <th className="px-3 py-2 font-medium">Warehouse</th>
              <th className="px-3 py-2 font-medium">Produced</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={8} className="px-3 py-6 text-center text-muted-foreground">
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && rows.length === 0 && (
              <tr>
                <td colSpan={8} className="px-3 py-6 text-center text-muted-foreground">
                  No rolls match.
                </td>
              </tr>
            )}
            {rows.map((r) => (
              <tr
                key={r.id}
                className="cursor-pointer border-b last:border-0 hover:bg-muted/30"
                onClick={() => toggle(r)}
              >
                <td className="px-3 py-2">
                  <input
                    type="checkbox"
                    aria-label={`Select ${r.roll_no}`}
                    checked={!!chosen[r.id]}
                    onChange={() => toggle(r)}
                    onClick={(e) => e.stopPropagation()}
                  />
                </td>
                <td className="px-3 py-2 font-medium">{r.roll_no}</td>
                <td className="px-3 py-2">{String(r.quality_name)}</td>
                <td className="px-3 py-2">{String(r.color_name)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatMeters(r.length_m)}</td>
                <td className="px-3 py-2">
                  <Badge
                    variant={r.grade === "A" ? "success" : r.grade === "B" ? "warning" : "danger"}
                  >
                    {String(r.grade)}
                  </Badge>
                </td>
                <td className="px-3 py-2">{String(r.warehouse_code)}</td>
                <td className="px-3 py-2">
                  <DateText value={String(r.produced_date)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm">
        <span className="text-muted-foreground">
          Page {page} / {pages} · {data?.count ?? 0} rolls
        </span>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
          >
            Prev
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= pages}
            onClick={() => setPage(page + 1)}
          >
            Next
          </Button>
        </div>
      </div>
      <div className="mt-4 flex items-center justify-between border-t pt-4">
        <span className="text-sm">
          <b>{Object.keys(chosen).length}</b> rolls selected ·{" "}
          <b className="tabular-nums">{formatMeters(total)}</b> m
        </span>
        <div className="flex gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={finish} disabled={Object.keys(chosen).length === 0}>
            Add selected rolls
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
