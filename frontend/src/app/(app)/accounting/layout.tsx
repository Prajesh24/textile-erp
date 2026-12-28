import { SubNav } from "@/components/sub-nav";
import { requireModule } from "@/lib/session-server";

export default async function AccountingLayout({ children }: { children: React.ReactNode }) {
  await requireModule("accounting");
  return (
    <div>
      <SubNav
        items={[
          { href: "/accounting", label: "Chart of accounts" },
          { href: "/accounting/journals", label: "Vouchers & journals" },
          { href: "/accounting/period", label: "Period lock & year end" },
        ]}
      />
      {children}
    </div>
  );
}
