"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { findReport } from "@/lib/reports-config";

interface Entry {
  slug: string;
  title: string;
  group: string;
}

export default function ReportsIndex() {
  // The API lists only the reports this role may open.
  const { data, isLoading, error } = useQuery({
    queryKey: ["reports-index"],
    queryFn: () => api<Entry[]>("reports/"),
  });
  const groups = [...new Set((data ?? []).map((r) => r.group))];
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">Reports</h1>
        <p className="text-sm text-muted-foreground">
          Every report can be printed or exported to Excel and PDF.
        </p>
      </div>
      {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {groups.map((group) => (
        <section key={group} className="space-y-3">
          <h2 className="text-lg font-semibold">{group}</h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {data!
              .filter((r) => r.group === group)
              .map((r) => (
                <Link key={r.slug} href={`/reports/${r.slug}`}>
                  <Card className="h-full transition-colors hover:bg-accent">
                    <CardHeader>
                      <CardTitle className="text-base">{r.title}</CardTitle>
                      <CardDescription>{findReport(r.slug)?.description}</CardDescription>
                    </CardHeader>
                  </Card>
                </Link>
              ))}
          </div>
        </section>
      ))}
    </div>
  );
}
