"use client";

// RepoPulse: each team card links to the team's repository in RepoPulse. The page
// itself only holds the login the workbench uses to find those repositories.

import { ToolPlaceholder } from "@/components/ToolPlaceholder";

export function RepoPulseToolPage() {
  return (
    <ToolPlaceholder
      toolId="repopulse"
      title="RepoPulse"
      intro="Each team card gets a RepoPulse button that opens the team's repository in RepoPulse: health, contributors, commit quality, and pull requests. Add your RepoPulse email and password, then use Find links on a team card. The workbench only reads from RepoPulse."
      planned={[
        "Show each team's repository health and contributor balance on its page",
        "Flag teams whose activity has stalled",
      ]}
    />
  );
}
