import { SubNav } from "@/components/sub-nav";
import { requireModule } from "@/lib/session-server";

export default async function InventoryLayout({ children }: { children: React.ReactNode }) {
  await requireModule("inventory");
  return (
    <div>
      <SubNav
        items={[
          { href: "/inventory", label: "Overview" },
          { href: "/inventory/yarn", label: "Yarn" },
          { href: "/inventory/looms", label: "Looms" },
          { href: "/inventory/rolls", label: "Fabric in stock" },
          { href: "/inventory/movements", label: "Stock ledger" },
        ]}
      />
      {children}
    </div>
  );
}
