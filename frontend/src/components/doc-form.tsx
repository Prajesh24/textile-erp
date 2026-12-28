"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useForm, useFieldArray, useWatch, type FieldValues } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { BsHint } from "@/components/date-mode";
import { FormField } from "@/components/form-field";
import { FkSelect } from "@/components/master-page";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import { buildSchema, isNum, toDefaults, toPayload } from "@/lib/form-schema";
import type { FieldDef } from "@/lib/masters-config";
import type { Option, Row } from "@/lib/query";

export interface LineCol {
  name: string;
  label: string;
  type: "fk" | "number" | "text" | "select";
  width?: string; // CSS grid track, e.g. "1fr" or "7rem"
  required?: boolean;
  /** For numbers: must be > 0 (default) unless `allowZero`. */
  allowZero?: boolean;
  fk?: FieldDef["fk"];
  options?: Option[];
  placeholder?: string;
  defaultValue?: string;
  /** Read-only value computed from the other cells of the same line. */
  computed?: (line: Record<string, string>) => string;
}

export type FormValues = FieldValues & { lines: Record<string, string>[] };

export interface DocFormConfig {
  endpoint: string;
  singular: string;
  header: FieldDef[];
  lineLabel: string;
  lines: LineCol[];
  /** Summary lines under the table, e.g. totals with VAT. */
  totals?: (v: FormValues) => [string, string][];
  /** Return a message to block submit (cross-field checks). */
  validate?: (v: FormValues) => string | null;
  /** Override the request body (default maps header + lines generically). */
  toBody?: (v: FormValues) => unknown;
  /** Map an existing row to line values when editing. */
  fromLine?: (line: Row) => Record<string, string>;
  /** Lines may be left empty (e.g. an invoice taken from a goods receipt). */
  optionalLines?: boolean;
  submitLabel?: string;
  hint?: string;
  /** Called with the created/updated record. */
  onSaved?: (saved: Row) => void;
}

const trim = (v: unknown) =>
  v === null || v === undefined
    ? ""
    : String(v)
        .replace(/(\.\d*?)0+$/, "$1")
        .replace(/\.$/, "");

function lineSchema(cols: LineCol[], optional = false) {
  const shape: Record<string, z.ZodTypeAny> = {};
  for (const c of cols) {
    if (optional) shape[c.name] = z.string().optional();
    else if (c.computed) shape[c.name] = z.string().optional();
    else if (c.type === "number")
      shape[c.name] = c.required
        ? z.string().refine((v) => isNum(v) && (c.allowZero ? Number(v) >= 0 : Number(v) > 0), {
            message: c.allowZero ? "Enter a number" : "Must be greater than 0",
          })
        : z.string().refine((v) => v === "" || isNum(v), "Enter a number");
    else if (c.type === "fk" || c.type === "select")
      shape[c.name] = c.required ? z.string().min(1, "Required") : z.string();
    else shape[c.name] = c.required ? z.string().trim().min(1, "Required") : z.string();
  }
  return z.object(shape);
}

function defaultBody(cfg: DocFormConfig, v: FormValues) {
  const body: Record<string, unknown> = toPayload(cfg.header, v);
  const filled = v.lines.filter((l) =>
    cfg.lines.some(
      (c) => !c.computed && c.name in l && (l[c.name] ?? "") !== "" && l[c.name] !== c.defaultValue,
    ),
  );
  body.lines = (cfg.optionalLines ? filled : v.lines).map((l) => {
    const out: Record<string, unknown> = {};
    for (const c of cfg.lines) {
      if (c.computed) continue;
      const raw = l[c.name];
      if (raw === "" || raw === undefined) {
        if (c.type === "fk") out[c.name] = null;
        continue;
      }
      out[c.name] = c.type === "fk" ? Number(raw) : raw;
    }
    return out;
  });
  return body;
}

function LineCell({
  col,
  name,
  register,
  value,
  error,
}: {
  col: LineCol;
  name: string;
  register: ReturnType<typeof useForm>["register"];
  value: string;
  error?: string;
}) {
  return (
    <div>
      {col.computed ? (
        <div className="flex h-10 items-center justify-end rounded-md bg-muted/50 px-3 text-sm tabular-nums">
          {value || "—"}
        </div>
      ) : col.type === "fk" ? (
        <FkSelect
          field={{ name, label: col.label, type: "fk", fk: col.fk }}
          aria-label={col.label}
          {...register(name)}
        />
      ) : col.type === "select" ? (
        <Select aria-label={col.label} {...register(name)}>
          {col.options?.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      ) : (
        <Input
          aria-label={col.label}
          placeholder={col.placeholder ?? col.label}
          inputMode={col.type === "number" ? "decimal" : undefined}
          {...register(name)}
        />
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}

export function DocForm({
  cfg,
  initial,
  onDone,
}: {
  cfg: DocFormConfig;
  initial?: Row;
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const today = new Date().toISOString().slice(0, 10);

  const blankLine = () =>
    Object.fromEntries(cfg.lines.map((c) => [c.name, c.defaultValue ?? ""])) as Record<
      string,
      string
    >;
  const defaults: FormValues = {
    ...toDefaults(cfg.header, initial),
    lines: (initial?.lines as Row[] | undefined)?.map(
      (l) =>
        cfg.fromLine?.(l) ??
        (Object.fromEntries(
          cfg.lines.map((c) => [
            c.name,
            c.type === "number" ? trim(l[c.name]) : String(l[c.name] ?? ""),
          ]),
        ) as Record<string, string>),
    ) ?? [blankLine()],
  };
  for (const f of cfg.header)
    if (f.type === "date" && !defaults[f.name] && f.name === "date") defaults[f.name] = today;

  const schema = z.object({
    ...buildSchema(cfg.header).shape,
    lines: cfg.optionalLines
      ? z.array(lineSchema(cfg.lines, true))
      : z.array(lineSchema(cfg.lines)).min(1, `Add at least one ${cfg.lineLabel}`),
  });
  const {
    register,
    control,
    handleSubmit,
    setError,
    watch,
    formState: { errors },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: defaults });
  const { fields, append, remove } = useFieldArray({ control, name: "lines" });
  const watched = useWatch({ control }) as FormValues;

  const save = useMutation({
    mutationFn: (v: FormValues) => {
      const body = JSON.stringify(cfg.toBody ? cfg.toBody(v) : defaultBody(cfg, v));
      return initial
        ? api<Row>(`${cfg.endpoint}/${initial.id}/`, { method: "PUT", body })
        : api<Row>(`${cfg.endpoint}/`, { method: "POST", body });
    },
    onSuccess: (saved) => {
      toast.success(
        `${cfg.singular[0].toUpperCase()}${cfg.singular.slice(1)} ${initial ? "updated" : "saved"}`,
      );
      qc.invalidateQueries({ queryKey: ["list", cfg.endpoint] });
      qc.invalidateQueries({ queryKey: ["options"] });
      cfg.onSaved?.(saved);
      onDone();
    },
    onError: (e) => {
      if (e instanceof ApiError && e.data && typeof e.data === "object") {
        for (const [k, v] of Object.entries(e.data as Record<string, unknown>)) {
          if (cfg.header.some((f) => f.name === k))
            setError(k, { message: Array.isArray(v) ? String(v[0]) : String(v) });
        }
      }
      toast.error(e.message);
    },
  });

  function submit(v: FormValues) {
    const msg = cfg.validate?.(v);
    if (msg) {
      toast.error(msg);
      return;
    }
    save.mutate(v);
  }

  const track = [...cfg.lines.map((c) => c.width ?? "1fr"), "2.5rem"].join(" ");
  const lineErr = (i: number, name: string) =>
    (errors.lines as unknown as Record<string, Record<string, { message?: string }>> | undefined)?.[
      i
    ]?.[name]?.message;

  return (
    <form onSubmit={handleSubmit(submit)} className="space-y-5" noValidate>
      <div className="grid gap-4 sm:grid-cols-3">
        {cfg.header
          .filter((f) => !f.showWhen || f.showWhen(watched as Record<string, string>))
          .map((f) => {
            const err = errors[f.name]?.message as string | undefined;
            if (f.type === "checkbox")
              return (
                <label key={f.name} className="flex items-center gap-2 pt-6 text-sm font-medium">
                  <input type="checkbox" className="h-4 w-4" {...register(f.name)} /> {f.label}
                </label>
              );
            return (
              <div key={f.name} className={f.full ? "sm:col-span-3" : undefined}>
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
                      {!f.required && <option value="">—</option>}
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
                      type={f.type === "date" ? "date" : f.type === "number" ? "number" : "text"}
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

      <section>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold capitalize">{cfg.lineLabel}s</h3>
          <Button type="button" variant="outline" size="sm" onClick={() => append(blankLine())}>
            <Plus className="h-4 w-4" /> Add {cfg.lineLabel}
          </Button>
        </div>
        {errors.lines?.message && (
          <p className="mb-1 text-sm text-destructive">{errors.lines.message}</p>
        )}
        <div
          className="hidden gap-2 px-0.5 pb-1 text-xs font-medium text-muted-foreground sm:grid"
          style={{ gridTemplateColumns: track }}
        >
          {cfg.lines.map((c) => (
            <span key={c.name}>{c.label}</span>
          ))}
          <span />
        </div>
        <div className="space-y-2">
          {fields.map((f, i) => {
            const line = (watched.lines?.[i] ?? {}) as Record<string, string>;
            return (
              <div
                key={f.id}
                className="grid items-start gap-2"
                style={{ gridTemplateColumns: track }}
              >
                {cfg.lines.map((c) => (
                  <LineCell
                    key={c.name}
                    col={c}
                    name={`lines.${i}.${c.name}`}
                    register={register as never}
                    value={c.computed ? c.computed(line) : (line[c.name] ?? "")}
                    error={lineErr(i, c.name)}
                  />
                ))}
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove ${cfg.lineLabel}`}
                  disabled={fields.length === 1}
                  onClick={() => remove(i)}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            );
          })}
        </div>
        {cfg.totals && (
          <dl className="mt-3 ml-auto max-w-xs space-y-1 text-sm">
            {cfg.totals(watched).map(([k, v], i, all) => (
              <div
                key={k}
                className={`flex justify-between ${i === all.length - 1 ? "border-t pt-1 font-semibold" : ""}`}
              >
                <dt className="text-muted-foreground">{k}</dt>
                <dd className="tabular-nums">{v}</dd>
              </div>
            ))}
          </dl>
        )}
        {cfg.hint && <p className="mt-2 text-xs text-muted-foreground">{cfg.hint}</p>}
      </section>

      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : (cfg.submitLabel ?? (initial ? "Save changes" : "Save"))}
        </Button>
      </div>
    </form>
  );
}
