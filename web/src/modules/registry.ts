// Registry of tool modules shown in the sidebar and on the dashboard.
//
// To add a tool:
//   1. Create src/modules/<id>/ with its components.
//   2. Add a page at src/app/(app)/tools/<id>/page.tsx.
//   3. Add an entry below. The `id` must match the API module's id
//      (api/app/modules/<id>/module.py).
// See docs/adding-a-tool-module.md for the full walkthrough.

import {
  IconActivityHeartbeat,
  IconBrandGithub,
  IconDroplet,
  IconLayoutKanban,
  IconLink,
  IconRocket,
  IconWorldWww,
  type Icon,
} from "@tabler/icons-react";
import { type ComponentProps, createElement } from "react";

import { type TeamTab, teamHref } from "@/lib/teamLinks";

export interface ToolModuleEntry {
  id: string;
  name: string;
  href: string;
  icon: Icon;
  /** Has a tab on the team's page (/teams/<team id>?tab=<id>); the card's button opens it. */
  teamPanel?: boolean;
}

export const toolModules: ToolModuleEntry[] = [
  { id: "github", name: "GitHub", href: "/tools/github", icon: IconBrandGithub },
  { id: "linear", name: "Linear", href: "/tools/linear", icon: IconLayoutKanban },
  { id: "coolify", name: "Coolify", href: "/tools/coolify", icon: IconRocket, teamPanel: true },
  { id: "digitalocean", name: "DigitalOcean", href: "/tools/digitalocean", icon: IconDroplet },
  { id: "repopulse", name: "RepoPulse", href: "/tools/repopulse", icon: IconActivityHeartbeat },
  { id: "dns", name: "DNS", href: "/tools/dns", icon: IconWorldWww },
];

/** The team's page for a tool, if the tool has one. */
export function teamPanelHref(toolId: string, teamId: number): string | null {
  return toolModules.find((m) => m.id === toolId)?.teamPanel
    ? teamHref(teamId, toolId as TeamTab)
    : null;
}

/**
 * A tool module's icon, by module id (a plain link icon for anything else).
 * Used on team cards: <ToolIcon toolId="github" size={14} />
 */
export function ToolIcon({ toolId, ...props }: { toolId: string | null } & ComponentProps<Icon>) {
  return createElement(toolModules.find((m) => m.id === toolId)?.icon ?? IconLink, props);
}
