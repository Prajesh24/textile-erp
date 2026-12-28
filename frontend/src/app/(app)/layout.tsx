import { DateModeProvider } from "@/components/date-mode";
import { Sidebar } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";
import { SessionProvider } from "@/components/session";
import { requireUser } from "@/lib/session-server";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const user = await requireUser();
  return (
    <SessionProvider user={user}>
      <DateModeProvider>
        <div className="flex h-screen bg-muted/40">
          <Sidebar />
          <div className="flex min-w-0 flex-1 flex-col">
            <Topbar />
            <main className="flex-1 overflow-y-auto p-6">{children}</main>
          </div>
        </div>
      </DateModeProvider>
    </SessionProvider>
  );
}
