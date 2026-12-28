"use client";

import { MasterPage } from "@/components/master-page";
import { MAINTENANCE } from "@/lib/masters-config";

export default function MaintenancePage() {
  return <MasterPage cfg={MAINTENANCE} />;
}
