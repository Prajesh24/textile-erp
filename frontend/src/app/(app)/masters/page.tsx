import Link from "next/link";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { MASTERS } from "@/lib/masters-config";

export default function MastersIndex() {
  return (
    <div>
      <h1 className="mb-1 text-2xl font-semibold">Masters</h1>
      <p className="mb-4 text-sm text-muted-foreground">
        Reference data used across inventory, production, sales and accounting. Records are never
        deleted, only deactivated.
      </p>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {MASTERS.map((m) => (
          <Link key={m.slug} href={`/masters/${m.slug}`}>
            <Card className="transition-colors hover:bg-accent">
              <CardHeader>
                <CardTitle className="text-base">{m.title}</CardTitle>
                <CardDescription>{m.searchHint.replace("Search ", "Find by ")}</CardDescription>
              </CardHeader>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
