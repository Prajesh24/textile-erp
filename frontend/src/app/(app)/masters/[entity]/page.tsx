"use client";

import { notFound } from "next/navigation";
import { use } from "react";
import { MasterPage } from "@/components/master-page";
import { findMaster } from "@/lib/masters-config";

export default function MasterEntityPage({ params }: { params: Promise<{ entity: string }> }) {
  const { entity } = use(params);
  const cfg = findMaster(entity);
  if (!cfg) notFound();
  return <MasterPage key={cfg.slug} cfg={cfg} />;
}
