export type Role = "admin" | "accountant" | "sales" | "store" | "production";

export type ModuleKey =
  | "dashboard"
  | "masters"
  | "inventory"
  | "production"
  | "purchases"
  | "sales"
  | "accounting"
  | "reports"
  | "settings"
  | "users"
  | "audit";

export interface User {
  id: number;
  username: string;
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  role: Role;
  role_label: string;
  is_active: boolean;
  modules: ModuleKey[];
}

export interface AppContext {
  today_ad: string;
  today_bs: string;
  fiscal_year: { label: string; start_date: string; end_date: string };
  company_name: string;
  default_date_display: "bs" | "ad";
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}
