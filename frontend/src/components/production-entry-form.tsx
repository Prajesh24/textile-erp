"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useFieldArray, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { BsHint } from "@/components/date-mode";
import { FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import { formatKg, formatMeters } from "@/lib/format";
import { useOptions, type Row } from "@/lib/query";

const pos = z.string().refine((v) => v.trim() !== "" && Number(v) > 0, "Must be greater than 0");
const nonNeg = z.string().refine((v) => v === "" || Number(v) >= 0, "Cannot be negative");

const schema = z.object({
  date: z.string().min(1, "Required"),
  shift: z.enum(["day", "night"]),
  loom: z.string().min(1, "Required"),
  operator: z.string(),
  variant: z.string().min(1, "Required"),
  warehouse: z.string().min(1, "Required"),
  efficiency_pct: z
    .string()
    .refine((v) => v === "" || (Number(v) >= 0 && Number(v) <= 100), "Between 0 and 100"),
  downtime_minutes: z.string().refine((v) => v === "" || Number(v) >= 0, "Cannot be negative"),
  downtime_reason: z.string(),
  remarks: z.string(),
  yarn_lines: z
    .array(
      z.object({
        raw_material: z.string().min(1, "Required"),
        warehouse: z.string().min(1, "Required"),
        qty_kg: pos,
      }),
    )
    .min(1, "Record the yarn consumed"),
  roll_lines: z
    .array(
      z.object({
        length_m: pos,
        weight_kg: nonNeg,
        grade: z.enum(["A", "B", "REJECT"]),
      }),
    )
    .min(1, "Add at least one roll"),
});
type Values = z.infer<typeof schema>;

const err = (e: unknown) => (e as { message?: string } | undefined)?.message;
const sum = (xs: (string | undefined)[]) => xs.reduce((s, x) => s + (Number(x) || 0), 0);

export function ProductionEntryForm({ initial, onDone }: { initial?: Row; onDone: () => void }) {
  const qc = useQueryClient();
  const looms = useOptions("masters/looms", (r) => String(r.code));
  const operators = useOptions("masters/employees", (r) => String(r.name));
  const variants = useOptions("masters/variants");
  const warehouses = useOptions("masters/warehouses");
  const yarns = useOptions("masters/raw-materials", undefined, { type: "yarn" });
  const today = new Date().toISOString().slice(0, 10);

  const str = (v: unknown) => (v === null || v === undefined ? "" : String(v));
  const trim = (v: unknown) =>
    str(v)
      .replace(/(\.\d*?)0+$/, "$1")
      .replace(/\.$/, "");
  const yl = (initial?.yarn_lines as Row[] | undefined)?.map((l) => ({
    raw_material: str(l.raw_material),
    warehouse: str(l.warehouse),
    qty_kg: trim(l.qty_kg),
  }));
  const rl = (initial?.roll_lines as Row[] | undefined)?.map((l) => ({
    length_m: trim(l.length_m),
    weight_kg: trim(l.weight_kg),
    grade: str(l.grade) as "A" | "B" | "REJECT",
  }));

  const {
    register,
    control,
    handleSubmit,
    setError,
    formState: { errors },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      date: str(initial?.date) || today,
      shift: (str(initial?.shift) || "day") as "day" | "night",
      loom: str(initial?.loom),
      operator: str(initial?.operator),
      variant: str(initial?.variant),
      warehouse: str(initial?.warehouse),
      efficiency_pct: trim(initial?.efficiency_pct),
      downtime_minutes: str(initial?.downtime_minutes ?? "0"),
      downtime_reason: str(initial?.downtime_reason),
      remarks: str(initial?.remarks),
      yarn_lines: yl?.length ? yl : [{ raw_material: "", warehouse: "", qty_kg: "" }],
      roll_lines: rl?.length ? rl : [{ length_m: "", weight_kg: "", grade: "A" }],
    },
  });
  const yarn = useFieldArray({ control, name: "yarn_lines" });
  const rolls = useFieldArray({ control, name: "roll_lines" });
  const watched = useWatch({ control });
  const meters = sum((watched.roll_lines ?? []).map((l) => l?.length_m));
  const kg = sum((watched.yarn_lines ?? []).map((l) => l?.qty_kg));

  const save = useMutation({
    mutationFn: (v: Values) => {
      const body = JSON.stringify({
        date: v.date,
        shift: v.shift,
        loom: Number(v.loom),
        operator: v.operator ? Number(v.operator) : null,
        variant: Number(v.variant),
        warehouse: Number(v.warehouse),
        efficiency_pct: v.efficiency_pct === "" ? null : v.efficiency_pct,
        downtime_minutes: Number(v.downtime_minutes || 0),
        downtime_reason: v.downtime_reason,
        remarks: v.remarks,
        yarn_lines: v.yarn_lines.map((l) => ({
          raw_material: Number(l.raw_material),
          warehouse: Number(l.warehouse),
          qty_kg: l.qty_kg,
        })),
        roll_lines: v.roll_lines.map((l) => ({
          length_m: l.length_m,
          weight_kg: l.weight_kg || "0",
          grade: l.grade,
        })),
      });
      return initial
        ? api(`production/entries/${initial.id}/`, { method: "PUT", body })
        : api(`production/entries/`, { method: "POST", body });
    },
    onSuccess: () => {
      toast.success(initial ? "Entry updated" : "Draft saved - confirm it to post stock");
      qc.invalidateQueries({ queryKey: ["list", "production/entries"] });
      onDone();
    },
    onError: (e) => {
      if (e instanceof ApiError && e.data && typeof e.data === "object") {
        const d = e.data as Record<string, unknown>;
        for (const k of [
          "date",
          "shift",
          "loom",
          "variant",
          "warehouse",
          "efficiency_pct",
        ] as const) {
          if (d[k])
            setError(k, { message: String(Array.isArray(d[k]) ? (d[k] as unknown[])[0] : d[k]) });
        }
      }
      toast.error(e.message);
    },
  });

  const opts = (list: { value: string; label: string }[]) =>
    list.map((o) => (
      <option key={o.value} value={o.value}>
        {o.label}
      </option>
    ));

  return (
    <form onSubmit={handleSubmit((v) => save.mutate(v))} className="space-y-5" noValidate>
      <div className="grid gap-4 sm:grid-cols-4">
        <FormField label="Date *" htmlFor="date" error={errors.date?.message}>
          <Input id="date" type="date" max={today} {...register("date")} />
          <BsHint value={watched.date} />
        </FormField>
        <FormField label="Shift *">
          <Select {...register("shift")}>
            <option value="day">Day</option>
            <option value="night">Night</option>
          </Select>
        </FormField>
        <FormField label="Loom *" error={errors.loom?.message}>
          <Select {...register("loom")}>
            <option value="">Select…</option>
            {opts(looms.options)}
          </Select>
        </FormField>
        <FormField label="Operator">
          <Select {...register("operator")}>
            <option value="">—</option>
            {opts(operators.options)}
          </Select>
        </FormField>
        <div className="sm:col-span-2">
          <FormField label="Fabric woven *" error={errors.variant?.message}>
            <Select {...register("variant")}>
              <option value="">Quality - color…</option>
              {opts(variants.options)}
            </Select>
          </FormField>
        </div>
        <FormField label="Rolls go to *" error={errors.warehouse?.message}>
          <Select {...register("warehouse")}>
            <option value="">Warehouse…</option>
            {opts(warehouses.options)}
          </Select>
        </FormField>
        <FormField label="Efficiency %" error={errors.efficiency_pct?.message}>
          <Input inputMode="decimal" placeholder="optional" {...register("efficiency_pct")} />
        </FormField>
        <FormField label="Downtime (min)" error={errors.downtime_minutes?.message}>
          <Input inputMode="numeric" {...register("downtime_minutes")} />
        </FormField>
        <div className="sm:col-span-3">
          <FormField label="Downtime reason">
            <Input {...register("downtime_reason")} placeholder="e.g. Warp break" />
          </FormField>
        </div>
      </div>

      <section>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold">Yarn consumed</h3>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => yarn.append({ raw_material: "", warehouse: "", qty_kg: "" })}
          >
            <Plus className="h-4 w-4" /> Add yarn
          </Button>
        </div>
        {errors.yarn_lines?.message && (
          <p className="mb-1 text-sm text-destructive">{errors.yarn_lines.message}</p>
        )}
        <div className="space-y-2">
          {yarn.fields.map((f, i) => (
            <div key={f.id} className="grid items-start gap-2 sm:grid-cols-[1fr_11rem_8rem_2.5rem]">
              <div>
                <Select aria-label="Yarn" {...register(`yarn_lines.${i}.raw_material`)}>
                  <option value="">Yarn…</option>
                  {opts(yarns.options)}
                </Select>
                <p className="text-xs text-destructive">
                  {err(errors.yarn_lines?.[i]?.raw_material)}
                </p>
              </div>
              <div>
                <Select aria-label="Issue from" {...register(`yarn_lines.${i}.warehouse`)}>
                  <option value="">Issue from…</option>
                  {opts(warehouses.options)}
                </Select>
                <p className="text-xs text-destructive">{err(errors.yarn_lines?.[i]?.warehouse)}</p>
              </div>
              <div>
                <Input
                  aria-label="Kilograms"
                  placeholder="Kg"
                  inputMode="decimal"
                  {...register(`yarn_lines.${i}.qty_kg`)}
                />
                <p className="text-xs text-destructive">{err(errors.yarn_lines?.[i]?.qty_kg)}</p>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Remove yarn line"
                disabled={yarn.fields.length === 1}
                onClick={() => yarn.remove(i)}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          ))}
        </div>
      </section>

      <section>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold">Rolls produced</h3>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => rolls.append({ length_m: "", weight_kg: "", grade: "A" })}
          >
            <Plus className="h-4 w-4" /> Add roll
          </Button>
        </div>
        {errors.roll_lines?.message && (
          <p className="mb-1 text-sm text-destructive">{errors.roll_lines.message}</p>
        )}
        <div className="space-y-2">
          {rolls.fields.map((f, i) => (
            <div key={f.id} className="grid items-start gap-2 sm:grid-cols-[8rem_8rem_8rem_2.5rem]">
              <div>
                <Input
                  aria-label="Length in meters"
                  placeholder="Meters"
                  inputMode="decimal"
                  {...register(`roll_lines.${i}.length_m`)}
                />
                <p className="text-xs text-destructive">{err(errors.roll_lines?.[i]?.length_m)}</p>
              </div>
              <div>
                <Input
                  aria-label="Weight in kg"
                  placeholder="Kg"
                  inputMode="decimal"
                  {...register(`roll_lines.${i}.weight_kg`)}
                />
                <p className="text-xs text-destructive">{err(errors.roll_lines?.[i]?.weight_kg)}</p>
              </div>
              <Select aria-label="Grade" {...register(`roll_lines.${i}.grade`)}>
                <option value="A">Grade A</option>
                <option value="B">Grade B</option>
                <option value="REJECT">Reject</option>
              </Select>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Remove roll"
                disabled={rolls.fields.length === 1}
                onClick={() => rolls.remove(i)}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          ))}
        </div>
        <p className="mt-3 text-sm text-muted-foreground">
          Total <span className="font-semibold text-foreground">{formatMeters(meters)} m</span> from{" "}
          <span className="font-semibold text-foreground">{formatKg(kg)} kg</span> of yarn
          {meters > 0 && kg > 0 && (
            <>
              {" "}
              ={" "}
              <span className="font-semibold text-foreground">{(kg / meters).toFixed(4)} kg/m</span>
            </>
          )}
          . Each roll gets a number when the entry is confirmed.
        </p>
      </section>

      <FormField label="Remarks">
        <Textarea {...register("remarks")} />
      </FormField>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : initial ? "Save changes" : "Save draft"}
        </Button>
      </div>
    </form>
  );
}
