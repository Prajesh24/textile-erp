import { SubNav } from "@/components/sub-nav";
import { requireModule } from "@/lib/session-server";

export default async function ProductionLayout({ children }: { children: React.ReactNode }) {
  await requireModule("production");
  return (
    <div>
      <SubNav
        items={[
          { href: "/production", label: "Monthly production" },
          { href: "/production/loom-board", label: "Loom board" },
          { href: "/production/entries", label: "Production entries" },
          { href: "/production/maintenance", label: "Maintenance" },
        ]}
      />
      {children}
    </div>
  );
}
