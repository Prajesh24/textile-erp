import { notFound } from "next/navigation";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { findNavItem } from "@/lib/nav";
import { requireUser } from "@/lib/session-server";

// Placeholder for modules built in later phases. Unauthorised modules 404 (the API enforces the same rule).
export default async function ModulePlaceholder({
  params,
}: {
  params: Promise<{ module: string }>;
}) {
  const { module } = await params;
  const item = findNavItem(module);
  const user = await requireUser();
  if (!item || item.module === "dashboard" || !user.modules.includes(item.module)) notFound();

  return (
    <div className="space-y-4">
      <h1 className="flex items-center gap-2 text-2xl font-semibold">
        <item.icon className="h-6 w-6 text-primary" />
        {item.label}
      </h1>
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Coming in Phase {item.phase}</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          This module is not built yet.
        </CardContent>
      </Card>
    </div>
  );
}
