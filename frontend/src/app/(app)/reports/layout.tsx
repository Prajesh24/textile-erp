import { requireModule } from "@/lib/session-server";

export default async function ReportsLayout({ children }: { children: React.ReactNode }) {
  await requireModule("reports");
  return children;
}
