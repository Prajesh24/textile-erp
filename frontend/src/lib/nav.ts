import {
  BarChart3,
  Boxes,
  Calculator,
  ClipboardList,
  Factory,
  History,
  LayoutDashboard,
  Settings,
  ShoppingCart,
  Truck,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { ModuleKey } from "./types";

export interface NavItem {
  module: ModuleKey;
  href: string;
  label: string;
  icon: LucideIcon;
  phase: number; // phase in which the module gets built
}

export interface NavGroup {
  title: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    title: "Overview",
    items: [
      {
        module: "dashboard",
        href: "/dashboard",
        label: "Dashboard",
        icon: LayoutDashboard,
        phase: 6,
      },
    ],
  },
  {
    title: "Operations",
    items: [
      { module: "masters", href: "/masters", label: "Masters", icon: ClipboardList, phase: 1 },
      { module: "inventory", href: "/inventory", label: "Inventory", icon: Boxes, phase: 1 },
      { module: "production", href: "/production", label: "Production", icon: Factory, phase: 2 },
    ],
  },
  {
    title: "Trade",
    items: [
      { module: "purchases", href: "/purchases", label: "Purchases", icon: Truck, phase: 3 },
      { module: "sales", href: "/sales", label: "Sales", icon: ShoppingCart, phase: 4 },
    ],
  },
  {
    title: "Finance",
    items: [
      {
        module: "accounting",
        href: "/accounting",
        label: "Accounting",
        icon: Calculator,
        phase: 5,
      },
      { module: "reports", href: "/reports", label: "Reports", icon: BarChart3, phase: 1 },
    ],
  },
  {
    title: "Administration",
    items: [
      { module: "users", href: "/users", label: "Users", icon: Users, phase: 0 },
      { module: "audit", href: "/audit", label: "Audit log", icon: History, phase: 6 },
      { module: "settings", href: "/settings", label: "Settings", icon: Settings, phase: 6 },
    ],
  },
];

export const ALL_ITEMS = NAV.flatMap((g) => g.items);

export function findNavItem(module: string): NavItem | undefined {
  return ALL_ITEMS.find((i) => i.module === module);
}
