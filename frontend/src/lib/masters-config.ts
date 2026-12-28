import { materialLabel } from "@/lib/labels";
import type { Role } from "./types";

export type FieldType =
  "text" | "number" | "textarea" | "select" | "fk" | "checkbox" | "email" | "date" | "password";

export interface FieldDef {
  name: string;
  label: string;
  type: FieldType;
  required?: boolean;
  options?: { value: string; label: string }[];
  fk?: {
    endpoint: string;
    label?: (r: Record<string, unknown>) => string;
    params?: Record<string, string>;
    /** Offer "+ Add new…" in the dropdown: creates a record from just a name (and phone). */
    create?: { singular: string; kind?: "yarn" };
  };
  step?: string;
  hint?: string;
  /** What to send when the field is left blank: omit it (default) or send null. */
  blank?: "omit" | "null";
  full?: boolean;
  /** Value to start with on a new record (instead of blank). */
  defaultValue?: string;
  /** Show this field only when the form's current values satisfy the condition. */
  showWhen?: (values: Record<string, string>) => boolean;
}

export interface ColumnConf {
  key: string;
  label: string;
  kind?: "date";
  sortKey?: string;
  align?: "right";
  render?: (row: Record<string, unknown>) => string;
}

export interface MasterConfig {
  slug: string;
  title: string;
  singular: string;
  endpoint: string;
  /** Roles (besides Admin) who may create/edit. Mirrors the API; the API is authoritative. */
  writeRoles: Role[];
  columns: ColumnConf[];
  fields: FieldDef[];
  searchHint: string;
  /** Rows per page (default 25). */
  pageSize?: number;
  /** How 'deactivate' is done: DELETE (default, soft delete) or PATCH is_active=false (users). */
  deactivateVia?: "delete" | "patch";
  filters?: { name: string; label: string; options: { value: string; label: string }[] }[];
}

const s = (v: unknown) => (v === null || v === undefined ? "" : String(v));

export const MASTERS: MasterConfig[] = [
  {
    slug: "qualities",
    title: "Fabric qualities",
    singular: "fabric quality",
    endpoint: "masters/qualities",
    writeRoles: ["store", "production"],
    searchHint: "Search code, name, weave…",
    columns: [
      { key: "code", label: "Code", sortKey: "code" },
      { key: "name", label: "Name", sortKey: "name" },
      { key: "weave_type", label: "Weave" },
      { key: "gsm", label: "GSM", align: "right" },
      { key: "width_inch", label: "Width (in)", align: "right" },
      { key: "standard_rate", label: "Std rate / m", sortKey: "standard_rate", align: "right" },
    ],
    fields: [
      { name: "code", label: "Code", type: "text", required: true },
      { name: "name", label: "Name", type: "text", required: true },
      { name: "weave_type", label: "Weave type", type: "text" },
      { name: "gsm", label: "GSM", type: "number", step: "0.01", blank: "null" },
      { name: "width_inch", label: "Width (inches)", type: "number", step: "0.01", blank: "null" },
      { name: "warp_count", label: "Warp count", type: "text" },
      { name: "weft_count", label: "Weft count", type: "text" },
      { name: "reed_pick", label: "Reed / pick", type: "text" },
      {
        name: "warp_yarn",
        label: "Warp yarn used",
        type: "fk",
        fk: {
          endpoint: "masters/raw-materials",
          label: materialLabel,
          params: { type: "yarn" },
        },
        blank: "null",
        hint: "Rolls added to stock use up this yarn automatically",
      },
      {
        name: "warp_bags_per_100m",
        label: "Warp bags per 100 m",
        type: "number",
        step: "0.001",
      },
      {
        name: "weft_yarn",
        label: "Weft yarn used",
        type: "fk",
        fk: {
          endpoint: "masters/raw-materials",
          label: materialLabel,
          params: { type: "yarn" },
        },
        blank: "null",
      },
      {
        name: "weft_bags_per_100m",
        label: "Weft bags per 100 m",
        type: "number",
        step: "0.001",
      },
      {
        name: "standard_rate",
        label: "Standard rate per meter (NPR)",
        type: "number",
        step: "0.01",
      },
      { name: "description", label: "Description", type: "textarea", full: true },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "colors",
    title: "Colors",
    singular: "color",
    endpoint: "masters/colors",
    writeRoles: ["store", "production"],
    searchHint: "Search code or name…",
    columns: [
      { key: "code", label: "Code", sortKey: "code" },
      { key: "name", label: "Name", sortKey: "name" },
      { key: "hex", label: "Hex" },
    ],
    fields: [
      { name: "code", label: "Code", type: "text", required: true },
      { name: "name", label: "Name", type: "text", required: true },
      { name: "hex", label: "Hex colour", type: "text", hint: "e.g. #1F2A5A" },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "variants",
    title: "Fabric variants",
    singular: "fabric variant",
    endpoint: "masters/variants",
    writeRoles: ["store", "sales"],
    searchHint: "Search SKU, quality, color…",
    columns: [
      { key: "sku", label: "SKU", sortKey: "sku" },
      { key: "quality_name", label: "Quality" },
      { key: "color_name", label: "Color" },
      { key: "selling_price", label: "Price / m", sortKey: "selling_price", align: "right" },
      { key: "reorder_level_m", label: "Reorder (m)", align: "right" },
    ],
    fields: [
      {
        name: "quality",
        label: "Quality",
        type: "fk",
        required: true,
        fk: { endpoint: "masters/qualities" },
      },
      {
        name: "color",
        label: "Color",
        type: "fk",
        required: true,
        fk: { endpoint: "masters/colors" },
      },
      {
        name: "selling_price",
        label: "Selling price per meter (NPR)",
        type: "number",
        step: "0.01",
      },
      { name: "reorder_level_m", label: "Reorder level (meters)", type: "number", step: "0.01" },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "raw-materials",
    title: "Raw materials",
    singular: "raw material",
    endpoint: "masters/raw-materials",
    writeRoles: ["store"],
    searchHint: "Search code, name, count…",
    columns: [
      { key: "code", label: "Code", sortKey: "code" },
      { key: "name", label: "Name", sortKey: "name" },
      { key: "type", label: "Type", sortKey: "type" },
      { key: "count_denier", label: "Count / denier" },
      { key: "color_name", label: "Color" },
      { key: "company", label: "Company" },
      { key: "unit_code", label: "Unit" },
      { key: "reorder_level", label: "Reorder level", align: "right" },
    ],
    filters: [
      {
        name: "type",
        label: "Type",
        options: [
          { value: "yarn", label: "Yarn" },
          { value: "dye", label: "Dye" },
          { value: "chemical", label: "Chemical" },
          { value: "consumable", label: "Consumable" },
        ],
      },
    ],
    fields: [
      { name: "code", label: "Code", type: "text", required: true },
      { name: "name", label: "Name", type: "text", required: true },
      {
        name: "type",
        label: "Type",
        type: "select",
        required: true,
        options: [
          { value: "yarn", label: "Yarn" },
          { value: "dye", label: "Dye" },
          { value: "chemical", label: "Chemical" },
          { value: "consumable", label: "Consumable" },
        ],
      },
      {
        name: "count_denier",
        label: "Count / denier",
        type: "text",
        hint: "Yarn only, e.g. 30s or 150D",
      },
      {
        name: "color",
        label: "Color",
        type: "fk",
        fk: { endpoint: "masters/colors" },
        blank: "null",
        hint: "Yarn only",
      },
      { name: "company", label: "Company / brand", type: "text", hint: "Yarn only" },
      {
        name: "unit",
        label: "Unit",
        type: "fk",
        required: true,
        fk: { endpoint: "masters/units", label: (r) => s(r.code) },
      },
      { name: "reorder_level", label: "Reorder level", type: "number", step: "0.001" },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "customers",
    title: "Customers",
    singular: "customer",
    endpoint: "masters/customers",
    writeRoles: ["sales", "accountant"],
    searchHint: "Search name, PAN, phone…",
    columns: [
      { key: "name", label: "Name", sortKey: "name" },
      { key: "pan_vat_no", label: "PAN / VAT" },
      { key: "phone", label: "Phone" },
      { key: "credit_limit", label: "Credit limit", sortKey: "credit_limit", align: "right" },
      { key: "credit_days", label: "Credit days", align: "right" },
      { key: "opening_balance", label: "Opening balance", align: "right" },
    ],
    fields: [
      { name: "name", label: "Name", type: "text", required: true, full: true },
      { name: "pan_vat_no", label: "PAN / VAT no.", type: "text" },
      { name: "phone", label: "Phone", type: "text" },
      { name: "email", label: "Email", type: "email" },
      { name: "credit_limit", label: "Credit limit (NPR)", type: "number", step: "0.01" },
      { name: "credit_days", label: "Credit days", type: "number", step: "1" },
      {
        name: "opening_balance",
        label: "Opening balance (NPR)",
        type: "number",
        step: "0.01",
        hint: "Positive = customer owes us",
      },
      { name: "address", label: "Address", type: "textarea", full: true },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "suppliers",
    title: "Suppliers",
    singular: "supplier",
    endpoint: "masters/suppliers",
    writeRoles: ["accountant", "store"],
    searchHint: "Search name, PAN, phone…",
    columns: [
      { key: "name", label: "Name", sortKey: "name" },
      { key: "pan_vat_no", label: "PAN / VAT" },
      { key: "phone", label: "Phone" },
      { key: "credit_days", label: "Credit days", align: "right" },
      { key: "opening_balance", label: "Opening balance", align: "right" },
    ],
    fields: [
      { name: "name", label: "Name", type: "text", required: true, full: true },
      { name: "pan_vat_no", label: "PAN / VAT no.", type: "text" },
      { name: "phone", label: "Phone", type: "text" },
      { name: "email", label: "Email", type: "email" },
      { name: "credit_days", label: "Credit days", type: "number", step: "1" },
      {
        name: "opening_balance",
        label: "Opening balance (NPR)",
        type: "number",
        step: "0.01",
        hint: "Positive = we owe the supplier",
      },
      { name: "address", label: "Address", type: "textarea", full: true },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "looms",
    title: "Looms",
    singular: "loom",
    endpoint: "masters/looms",
    writeRoles: ["production"],
    searchHint: "Search code, name, model…",
    columns: [
      { key: "code", label: "Code", sortKey: "code" },
      { key: "name", label: "Name" },
      { key: "model_type", label: "Type / model" },
      { key: "max_width_inch", label: "Max width (in)", align: "right" },
      { key: "status", label: "Status", sortKey: "status" },
      { key: "current_quality_name", label: "Running fabric" },
      { key: "current_color_name", label: "Running color" },
    ],
    filters: [
      {
        name: "status",
        label: "Status",
        options: [
          { value: "running", label: "Running" },
          { value: "idle", label: "Idle" },
          { value: "maintenance", label: "Maintenance" },
          { value: "breakdown", label: "Breakdown" },
        ],
      },
    ],
    fields: [
      { name: "code", label: "Code", type: "text", required: true },
      { name: "name", label: "Name", type: "text" },
      { name: "model_type", label: "Type / model", type: "text" },
      {
        name: "max_width_inch",
        label: "Max width (inches)",
        type: "number",
        step: "0.01",
        blank: "null",
      },
      {
        name: "status",
        label: "Status",
        type: "select",
        required: true,
        options: [
          { value: "running", label: "Running" },
          { value: "idle", label: "Idle" },
          { value: "maintenance", label: "Maintenance" },
          { value: "breakdown", label: "Breakdown" },
        ],
      },
      {
        name: "current_quality",
        label: "Running fabric type",
        type: "fk",
        fk: { endpoint: "masters/qualities" },
        blank: "null",
      },
      {
        name: "current_color",
        label: "Running color",
        type: "fk",
        fk: { endpoint: "masters/colors" },
        blank: "null",
      },
      { name: "notes", label: "Notes", type: "textarea", full: true },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "warehouses",
    title: "Warehouses",
    singular: "warehouse",
    endpoint: "masters/warehouses",
    writeRoles: ["store"],
    searchHint: "Search code or name…",
    columns: [
      { key: "code", label: "Code", sortKey: "code" },
      { key: "name", label: "Name", sortKey: "name" },
    ],
    fields: [
      { name: "code", label: "Code", type: "text", required: true },
      { name: "name", label: "Name", type: "text", required: true },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "units",
    title: "Units",
    singular: "unit",
    endpoint: "masters/units",
    writeRoles: ["store"],
    searchHint: "Search code or name…",
    columns: [
      { key: "code", label: "Code", sortKey: "code" },
      { key: "name", label: "Name" },
    ],
    fields: [
      { name: "code", label: "Code", type: "text", required: true },
      { name: "name", label: "Name", type: "text", required: true },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
  {
    slug: "employees",
    title: "Employees",
    singular: "employee",
    endpoint: "masters/employees",
    writeRoles: ["production"],
    searchHint: "Search name, phone, role…",
    columns: [
      { key: "name", label: "Name", sortKey: "name" },
      { key: "phone", label: "Phone" },
      { key: "role", label: "Role" },
    ],
    fields: [
      { name: "name", label: "Name", type: "text", required: true },
      { name: "phone", label: "Phone", type: "text" },
      { name: "role", label: "Role", type: "text", hint: "e.g. Loom operator" },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
  },
];

export const findMaster = (slug: string) => MASTERS.find((m) => m.slug === slug);

export function canWrite(role: Role, cfg: { writeRoles: Role[] }): boolean {
  return role === "admin" || cfg.writeRoles.includes(role);
}

/** Loom maintenance log: same CRUD page as the masters, served by the production module. */
export const MAINTENANCE: MasterConfig = {
  slug: "maintenance",
  title: "Maintenance log",
  singular: "maintenance record",
  endpoint: "production/maintenance",
  writeRoles: ["production"],
  searchHint: "Search loom, issue, action…",
  columns: [
    { key: "date", label: "Date", kind: "date", sortKey: "date" },
    { key: "loom_code", label: "Loom" },
    { key: "issue", label: "Issue" },
    { key: "action", label: "Action taken" },
    {
      key: "downtime_minutes",
      label: "Downtime (min)",
      sortKey: "downtime_minutes",
      align: "right",
    },
    { key: "cost", label: "Cost (NPR)", sortKey: "cost", align: "right" },
  ],
  fields: [
    {
      name: "loom",
      label: "Loom",
      type: "fk",
      required: true,
      fk: { endpoint: "masters/looms", label: (r) => String(r.code) },
    },
    { name: "date", label: "Date", type: "date", required: true },
    { name: "issue", label: "Issue", type: "text", required: true, full: true },
    { name: "action", label: "Action taken", type: "text", full: true },
    { name: "downtime_minutes", label: "Downtime (minutes)", type: "number", step: "1" },
    { name: "cost", label: "Cost (NPR)", type: "number", step: "0.01" },
    { name: "is_active", label: "Active", type: "checkbox" },
  ],
};

/** User management (Admin only): same CRUD page, deactivate instead of delete. */
export const USERS: MasterConfig = {
  slug: "users",
  title: "Users",
  singular: "user",
  endpoint: "auth/users",
  writeRoles: [],
  deactivateVia: "patch",
  searchHint: "Search username, name, email…",
  columns: [
    { key: "username", label: "Username", sortKey: "username" },
    { key: "first_name", label: "First name" },
    { key: "last_name", label: "Last name" },
    { key: "role_label", label: "Role", sortKey: "role" },
    { key: "email", label: "Email" },
  ],
  filters: [
    {
      name: "role",
      label: "Role",
      options: [
        { value: "admin", label: "Admin / Owner" },
        { value: "accountant", label: "Accountant" },
        { value: "sales", label: "Sales" },
        { value: "store", label: "Store keeper" },
        { value: "production", label: "Production supervisor" },
      ],
    },
  ],
  fields: [
    { name: "username", label: "Username", type: "text", required: true },
    {
      name: "role",
      label: "Role",
      type: "select",
      required: true,
      options: [
        { value: "admin", label: "Admin / Owner" },
        { value: "accountant", label: "Accountant" },
        { value: "sales", label: "Sales" },
        { value: "store", label: "Store keeper" },
        { value: "production", label: "Production supervisor" },
      ],
    },
    { name: "first_name", label: "First name", type: "text" },
    { name: "last_name", label: "Last name", type: "text" },
    { name: "email", label: "Email", type: "email" },
    { name: "phone", label: "Phone", type: "text" },
    {
      name: "password",
      label: "Password",
      type: "password",
      hint: "Required for a new user. Leave blank to keep the current password.",
    },
    { name: "is_active", label: "Active", type: "checkbox" },
  ],
};

/** Chart of accounts: tree codes (1000 Assets ... 5000 Expenses). System accounts cannot be deactivated. */
export const ACCOUNTS: MasterConfig = {
  slug: "accounts",
  title: "Chart of accounts",
  singular: "account",
  endpoint: "accounting/accounts",
  pageSize: 100,
  writeRoles: ["accountant"],
  searchHint: "Search code or name…",
  columns: [
    { key: "code", label: "Code", sortKey: "code" },
    { key: "name", label: "Name", sortKey: "name" },
    { key: "type", label: "Type", sortKey: "type" },
    { key: "parent_code", label: "Parent" },
    { key: "is_group", label: "Group", render: (r) => (r.is_group ? "Yes" : "") },
    { key: "system_key", label: "Auto-posting key" },
  ],
  filters: [
    {
      name: "type",
      label: "Type",
      options: ["asset", "liability", "equity", "income", "expense"].map((t) => ({
        value: t,
        label: t,
      })),
    },
  ],
  fields: [
    { name: "code", label: "Code", type: "text", required: true },
    { name: "name", label: "Name", type: "text", required: true },
    {
      name: "type",
      label: "Type",
      type: "select",
      required: true,
      options: ["asset", "liability", "equity", "income", "expense"].map((t) => ({
        value: t,
        label: t,
      })),
    },
    {
      name: "parent",
      label: "Parent group",
      type: "fk",
      blank: "null",
      fk: {
        endpoint: "accounting/accounts",
        label: (r) => `${r.code} - ${r.name}`,
        params: { is_group: "true" },
      },
    },
    { name: "is_group", label: "Group (holds other accounts, no postings)", type: "checkbox" },
    { name: "is_cash_bank", label: "Cash / bank account", type: "checkbox" },
    { name: "is_active", label: "Active", type: "checkbox" },
  ],
};
