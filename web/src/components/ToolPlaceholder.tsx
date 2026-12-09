"use client";

import { Stack, Text, Title } from "@mantine/core";

import { ToolKeys } from "@/components/ToolKeys";
import { ToolStatusAlert } from "@/components/ToolStatusAlert";

interface Props {
  toolId: string;
  title: string;
  intro: string;
}

/** A simple page for a tool: what it's for, whether it's set up, and its API keys. */
export function ToolPlaceholder({ toolId, title, intro }: Props) {
  return (
    <Stack gap="lg" maw={720}>
      <div>
        <Title order={2}>{title}</Title>
        <Text c="dimmed">{intro}</Text>
      </div>
      <ToolStatusAlert toolId={toolId} />
      <ToolKeys toolId={toolId} />
    </Stack>
  );
}
