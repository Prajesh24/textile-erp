import { SubNav } from "@/components/sub-nav";
import { MASTERS } from "@/lib/masters-config";
import { requireModule } from "@/lib/session-server";

export default async function MastersLayout({ children }: { children: React.ReactNode }) {
  await requireModule("masters");
  return (
    <div>
      <SubNav
        items={[
          { href: "/masters", label: "Overview" },
          ...MASTERS.map((m) => ({ href: `/masters/${m.slug}`, label: m.title })),
        ]}
      />
      {children}
    </div>
  );
}
