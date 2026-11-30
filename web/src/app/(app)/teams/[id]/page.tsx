"use client";

// /teams/<id>: one team's page (students, links, status, updates, Coolify).
// ?tab=updates|coolify opens a tab; &focus=<section> scrolls to it.

import { Skeleton } from "@mantine/core";
import { useParams } from "next/navigation";
import { Suspense } from "react";

import { TeamPage } from "@/components/teams/TeamPage";

export default function Page() {
  const { id } = useParams<{ id: string }>();
  return (
    <Suspense fallback={<Skeleton h={300} />}>
      <TeamPage teamId={Number(id)} />
    </Suspense>
  );
}
