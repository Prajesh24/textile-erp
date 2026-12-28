"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { useOptions } from "@/lib/query";

const NEW = "__new__";
const rand = () => Math.random().toString(36).slice(2, 7).toUpperCase();

/** Create a new yarn: quality, count, color and company. It gets its own card. */
export function AddYarnDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated?: (id: string) => void;
}) {
  const qc = useQueryClient();
  const refresh = () => {
    for (const k of ["yarn-stock", "report", "list", "options"])
      qc.invalidateQueries({ queryKey: [k] });
  };
  const colors = useOptions("masters/colors");
  const units = useQuery({
    queryKey: ["units"],
    queryFn: () => api<{ results: { id: number; code: string }[] }>("masters/units/?page_size=100"),
  });
  const [name, setName] = useState("");
  const [count, setCount] = useState("");
  const [color, setColor] = useState("");
  const [newColor, setNewColor] = useState("");
  const [company, setCompany] = useState("");

  const ready = name.trim() && company.trim() && (color === NEW ? newColor.trim() : color);

  const create = useMutation({
    mutationFn: async () => {
      const bag = units.data?.results.find((u) => u.code === "bag");
      if (!bag) throw new Error("The bag unit is missing. Add it under Masters → Units.");
      let c = color;
      if (color === NEW) {
        const r = await api<{ id: number }>("masters/colors/", {
          method: "POST",
          body: JSON.stringify({ code: `C-${rand()}`, name: newColor.trim() }),
        });
        c = String(r.id);
      }
      return api<{ id: number }>("masters/raw-materials/", {
        method: "POST",
        body: JSON.stringify({
          code: `YARN-${rand()}${rand()}`,
          name: name.trim(),
          type: "yarn",
          count_denier: count.trim(),
          color: Number(c),
          company: company.trim(),
          unit: bag.id,
        }),
      });
    },
    onSuccess: (r) => {
      toast.success("Yarn added");
      setName("");
      setCount("");
      setColor("");
      setNewColor("");
      setCompany("");
      refresh();
      onCreated?.(String((r as { id: number }).id));
      onClose();
    },
    onError: (e) => toast.error(e.message),
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Add yarn"
      description="Create a new yarn (quality, color and company). It gets its own card, where you add bags."
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
          <FormField label="Quality *" htmlFor="ay-name">
            <Input
              id="ay-name"
              placeholder="e.g. Cotton, Polyester"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </FormField>
          <FormField label="Count" htmlFor="ay-count">
            <Input
              id="ay-count"
              placeholder="30s"
              value={count}
              onChange={(e) => setCount(e.target.value)}
            />
          </FormField>
        </div>
        <FormField label="Color *" htmlFor="ay-color">
          <Select id="ay-color" value={color} onChange={(e) => setColor(e.target.value)}>
            <option value="">Select…</option>
            {colors.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
            <option value={NEW}>+ New color…</option>
          </Select>
        </FormField>
        {color === NEW && (
          <FormField label="New color name *" htmlFor="ay-newc">
            <Input id="ay-newc" value={newColor} onChange={(e) => setNewColor(e.target.value)} />
          </FormField>
        )}
        <FormField label="Company *" htmlFor="ay-company">
          <Input
            id="ay-company"
            placeholder="Who makes it"
            value={company}
            onChange={(e) => setCompany(e.target.value)}
          />
        </FormField>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="button"
            disabled={!ready || create.isPending}
            onClick={() => create.mutate()}
          >
            {create.isPending ? "Adding…" : "Add yarn"}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
