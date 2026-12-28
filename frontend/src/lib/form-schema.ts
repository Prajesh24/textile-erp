import type { FieldValues } from "react-hook-form";
import { z } from "zod";
import type { FieldDef } from "./masters-config";
import type { Row } from "./query";

export const isNum = (v: string) => v.trim() !== "" && !Number.isNaN(Number(v));

/** One zod validator per config field (values stay strings, as typed in the form). */
export function fieldValidator(f: FieldDef): z.ZodTypeAny {
  switch (f.type) {
    case "checkbox":
      return z.boolean();
    case "number":
      return f.required
        ? z.string().refine(isNum, "Enter a number")
        : z.string().refine((v) => v === "" || isNum(v), "Enter a number");
    case "fk":
    case "select":
    case "date":
      return f.required ? z.string().min(1, "Required") : z.string();
    case "email":
      return z
        .string()
        .refine((v) => v === "" || /^\S+@\S+\.\S+$/.test(v), "Invalid email")
        .refine((v) => !f.required || v !== "", "Required");
    default:
      return f.required ? z.string().trim().min(1, "Required") : z.string();
  }
}

export function buildSchema(fields: FieldDef[]) {
  return z.object(Object.fromEntries(fields.map((f) => [f.name, fieldValidator(f)])));
}

export function toDefaults(fields: FieldDef[], row?: Row): FieldValues {
  return Object.fromEntries(
    fields.map((f) => {
      const v = row?.[f.name];
      if (f.type === "checkbox") return [f.name, row ? Boolean(v) : true];
      if (v === null || v === undefined) return [f.name, row ? "" : (f.defaultValue ?? "")];
      // trim trailing zeros of decimals coming from the API ("5.000" -> "5")
      if (f.type === "number" && typeof v === "string" && v.includes("."))
        return [f.name, v.replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "")];
      return [f.name, String(v)];
    }),
  );
}

export function toPayload(fields: FieldDef[], values: FieldValues, isEdit = false) {
  const out: Record<string, unknown> = {};
  for (const f of fields) {
    const v = values[f.name];
    if (f.type === "checkbox") out[f.name] = v;
    else if (v === "" || v === undefined) {
      if (f.type === "password") continue; // blank password on edit = keep the current one
      if (f.blank === "null") out[f.name] = null;
      else if (f.type === "fk" && !f.required) out[f.name] = null;
      else if (["text", "textarea", "email"].includes(f.type)) out[f.name] = "";
    } else if (f.type === "fk") out[f.name] = Number(v);
    else out[f.name] = v;
  }
  void isEdit;
  return out;
}
