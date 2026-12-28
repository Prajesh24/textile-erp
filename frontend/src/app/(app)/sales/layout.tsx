import { SubNav } from "@/components/sub-nav";
import { requireModule } from "@/lib/session-server";

export default async function SalesLayout({ children }: { children: React.ReactNode }) {
  await requireModule("sales");
  return (
    <div>
      <SubNav
        items={[
          { href: "/sales", label: "Invoices" },
          { href: "/sales/quotations", label: "Quotations" },
          { href: "/sales/orders", label: "Sales orders" },
          { href: "/sales/deliveries", label: "Deliveries" },
          { href: "/sales/receipts", label: "Receipts" },
          { href: "/sales/returns", label: "Returns" },
        ]}
      />
      {children}
    </div>
  );
}
