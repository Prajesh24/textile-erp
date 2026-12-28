"use client";

import { notFound } from "next/navigation";
import { MasterPage } from "@/components/master-page";
import { useCan } from "@/components/session";
import { USERS } from "@/lib/masters-config";

export default function UsersPage() {
  const allowed = useCan("users");
  if (!allowed) notFound();
  return <MasterPage cfg={USERS} />;
}
