import { SubNav } from "@/components/sub-nav";
import { requireModule } from "@/lib/session-server";

export default async function PurchasesLayout({ children }: { children: React.ReactNode }) {
  await requireModule("purchases");
  return (
    <div>
      <SubNav
        items={[
          { href: "/purchases", label: "Purchase orders" },
          { href: "/purchases/receipts", label: "Goods receipts" },
          { href: "/purchases/invoices", label: "Invoices" },
          { href: "/purchases/payments", label: "Payments" },
        ]}
      />
      {children}
    </div>
  );
}
