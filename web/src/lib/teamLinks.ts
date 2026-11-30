// Links into a team's page (/teams/<id>): which tab to open, and which section to
// scroll to. Everything on a team's card links here, so clicking e.g. "1 update
// available" opens the team's Coolify tab right at its apps.

export type TeamTab = "overview" | "updates" | "coolify";

/** Sections that can be scrolled to (each is an element id on the team's page). */
export type TeamFocus = "students" | "github" | "linear" | "servers" | "apps";

export function teamHref(teamId: number, tab: TeamTab = "overview", focus?: TeamFocus): string {
  const q = new URLSearchParams();
  if (tab !== "overview") q.set("tab", tab);
  if (focus) q.set("focus", focus);
  const s = q.toString();
  return `/teams/${teamId}${s ? `?${s}` : ""}`;
}
