"use client";

import { MasterPage } from "@/components/master-page";
import { ACCOUNTS } from "@/lib/masters-config";

export default function ChartOfAccountsPage() {
  return <MasterPage cfg={ACCOUNTS} />;
}
