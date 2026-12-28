"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { notFound } from "next/navigation";
import { useEffect } from "react";
import { useForm, type FieldValues } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { FormField } from "@/components/form-field";
import { PageHeader } from "@/components/page-header";
import { useCan } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";

const PREFIXES: Record<string, string> = {
  invoice: "INV",
  sales_order: "SO",
  quotation: "QT",
  delivery: "DN",
  credit_note: "CN",
  receipt: "RCT",
  purchase_order: "PO",
  grn: "GRN",
  purchase_invoice: "PI",
  payment: "PMT",
  production: "PRD",
  journal: "JV",
  roll: "ROLL",
  opening: "OPN",
  adjustment: "ADJ",
  transfer: "TRF",
};
const LABELS: Record<string, string> = {
  invoice: "Sales invoice",
  sales_order: "Sales order",
  quotation: "Quotation",
  delivery: "Delivery challan",
  credit_note: "Credit note",
  receipt: "Customer receipt",
  purchase_order: "Purchase order",
  grn: "Goods receipt",
  purchase_invoice: "Purchase invoice",
  payment: "Supplier payment",
  production: "Production entry",
  journal: "Journal voucher",
  roll: "Fabric roll",
  opening: "Opening stock",
  adjustment: "Stock adjustment",
  transfer: "Stock transfer",
};

const schema = z.object({
  company_name: z.string().trim().min(1, "Required"),
  address: z.string(),
  phone: z.string(),
  email: z.string().refine((v) => v === "" || /^\S+@\S+\.\S+$/.test(v), "Invalid email"),
  pan_number: z
    .string()
    .refine((v) => v === "" || /^\d{9}$/.test(v), "A PAN/VAT number has 9 digits"),
  vat_registered: z.boolean(),
  vat_rate: z
    .string()
    .refine((v) => v !== "" && Number(v) >= 0 && Number(v) <= 100, "Between 0 and 100"),
  allow_negative_stock: z.boolean(),
  credit_limit_rule: z.enum(["warn", "block"]),
  default_date_display: z.enum(["bs", "ad"]),
  prefixes: z.record(
    z.string(),
    z
      .string()
      .refine((v) => v === "" || /^[A-Z0-9]{1,10}$/.test(v), "1-10 capital letters or digits"),
  ),
  logo_data_url: z.string(),
});
type Values = z.infer<typeof schema>;

export default function SettingsPage() {
  const allowed = useCan("settings");
  if (!allowed) notFound();
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<Record<string, unknown>>("core/settings/"),
  });
  const {
    register,
    handleSubmit,
    reset,
    setValue,
    watch,
    setError,
    formState: { errors, isDirty },
  } = useForm<Values>({ resolver: zodResolver(schema) });
  const logo = watch("logo_data_url");

  useEffect(() => {
    if (!data) return;
    const overrides = (data.document_prefixes ?? {}) as Record<string, string>;
    reset({
      company_name: String(data.company_name ?? ""),
      address: String(data.address ?? ""),
      phone: String(data.phone ?? ""),
      email: String(data.email ?? ""),
      pan_number: String(data.pan_number ?? ""),
      vat_registered: Boolean(data.vat_registered),
      vat_rate: String(data.vat_rate ?? "13"),
      allow_negative_stock: Boolean(data.allow_negative_stock),
      credit_limit_rule: data.credit_limit_rule as "warn" | "block",
      default_date_display: data.default_date_display as "bs" | "ad",
      prefixes: Object.fromEntries(Object.keys(PREFIXES).map((k) => [k, overrides[k] ?? ""])),
      logo_data_url: String(data.logo_data_url ?? ""),
    });
  }, [data, reset]);

  const save = useMutation({
    mutationFn: (v: Values) =>
      api("core/settings/", {
        method: "PATCH",
        body: JSON.stringify({
          ...v,
          prefixes: undefined,
          document_prefixes: Object.fromEntries(
            Object.entries(v.prefixes).filter(([, p]) => p !== ""),
          ),
        }),
      }),
    onSuccess: () => {
      toast.success("Settings saved");
      qc.invalidateQueries({ queryKey: ["settings"] });
      qc.invalidateQueries({ queryKey: ["core", "context"] });
    },
    onError: (e) => {
      if (e instanceof ApiError && e.data && typeof e.data === "object")
        for (const [k, v] of Object.entries(e.data as Record<string, unknown>))
          if (k in schema.shape)
            setError(k as keyof Values, { message: Array.isArray(v) ? String(v[0]) : String(v) });
      toast.error(e.message);
    },
  });

  function onLogo(file?: File) {
    if (!file) return;
    if (!/^image\/(png|jpeg|webp)$/.test(file.type))
      return void toast.error("Use a PNG, JPEG or WebP image.");
    if (file.size > 300_000) return void toast.error("The logo must be under 300 KB.");
    const reader = new FileReader();
    reader.onload = () => setValue("logo_data_url", String(reader.result), { shouldDirty: true });
    reader.readAsDataURL(file);
  }

  const err = (k: keyof Values) => errors[k]?.message as string | undefined;
  const check = (name: keyof Values & string, label: string, hint?: string) => (
    <label className="flex items-start gap-2 text-sm">
      <input type="checkbox" className="mt-1 h-4 w-4" {...register(name as never)} />
      <span>
        <span className="font-medium">{label}</span>
        {hint && <span className="block text-xs text-muted-foreground">{hint}</span>}
      </span>
    </label>
  );

  return (
    <form onSubmit={handleSubmit((v) => save.mutate(v))} className="space-y-5" noValidate>
      <PageHeader
        title="Settings"
        description="Company details printed on invoices, VAT, document numbering and the business rules."
        actions={
          <Button type="submit" disabled={save.isPending || !isDirty}>
            {save.isPending ? "Saving…" : "Save settings"}
          </Button>
        }
      />
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Company</CardTitle>
          <CardDescription>Shown on invoices, challans and statements.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <FormField label="Company name *" htmlFor="company_name" error={err("company_name")}>
            <Input id="company_name" {...register("company_name")} />
          </FormField>
          <FormField
            label="PAN / VAT number"
            htmlFor="pan_number"
            error={err("pan_number")}
            hint="9 digits"
          >
            <Input id="pan_number" inputMode="numeric" {...register("pan_number")} />
          </FormField>
          <div className="sm:col-span-2">
            <FormField label="Address" htmlFor="address">
              <Textarea id="address" {...register("address")} />
            </FormField>
          </div>
          <FormField label="Phone" htmlFor="phone">
            <Input id="phone" {...register("phone")} />
          </FormField>
          <FormField label="Email" htmlFor="email" error={err("email")}>
            <Input id="email" type="email" {...register("email")} />
          </FormField>
          <div className="sm:col-span-2">
            <FormField label="Logo" hint="PNG, JPEG or WebP, up to 300 KB. Printed on invoices.">
              <div className="flex items-center gap-4">
                {logo ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={logo}
                    alt="Company logo"
                    className="h-14 max-w-40 rounded border object-contain p-1"
                  />
                ) : (
                  <span className="text-sm text-muted-foreground">No logo</span>
                )}
                <Input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  aria-label="Logo file"
                  className="max-w-xs"
                  onChange={(e) => onLogo(e.target.files?.[0])}
                />
                {logo && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setValue("logo_data_url", "", { shouldDirty: true })}
                  >
                    Remove
                  </Button>
                )}
              </div>
              {err("logo_data_url") && (
                <p className="text-sm text-destructive">{err("logo_data_url")}</p>
              )}
            </FormField>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">VAT and display</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-3">
          <div className="pt-6">{check("vat_registered", "VAT registered")}</div>
          <FormField label="Standard VAT rate (%)" htmlFor="vat_rate" error={err("vat_rate")}>
            <Input id="vat_rate" inputMode="decimal" {...register("vat_rate")} />
          </FormField>
          <FormField label="Default date display" hint="Each user can switch in the top bar">
            <Select {...register("default_date_display")}>
              <option value="bs">Bikram Sambat (BS)</option>
              <option value="ad">Gregorian (AD)</option>
            </Select>
          </FormField>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Business rules</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          {check(
            "allow_negative_stock",
            "Allow negative stock",
            "Off (recommended): a sale, issue or transfer that would take stock below zero is refused.",
          )}
          <FormField label="When a customer exceeds their credit limit">
            <Select {...register("credit_limit_rule")}>
              <option value="warn">Warn, but allow the invoice</option>
              <option value="block">Block the invoice</option>
            </Select>
          </FormField>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Document numbering</CardTitle>
          <CardDescription>
            Numbers look like <b>INV-2083/84-00001</b> and restart every fiscal year. Leave a prefix
            blank to use the default. Changing a prefix does not rename existing documents.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-4">
          {Object.entries(PREFIXES).map(([key, def]) => (
            <FormField
              key={key}
              label={LABELS[key]}
              htmlFor={`prefix-${key}`}
              error={(errors.prefixes as FieldValues | undefined)?.[key]?.message}
            >
              <Input
                id={`prefix-${key}`}
                placeholder={def}
                {...register(`prefixes.${key}` as never)}
              />
            </FormField>
          ))}
        </CardContent>
      </Card>
    </form>
  );
}
