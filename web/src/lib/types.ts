// TypeScript shapes for data the API returns. Keep these in sync with the
// Pydantic schemas in api/app/**/schemas.py. (The full, always-current list is
// at http://localhost:8000/api/docs.)

export interface User {
  id: number;
  email: string;
  full_name: string;
  is_active: boolean;
  is_superuser: boolean;
  created_at: string;
}

export interface ToolInfo {
  id: string;
  name: string;
  description: string;
  configured: boolean;
}

export interface ToolStatus {
  configured: boolean;
  message: string;
  missing_user_credentials: string[];
  missing_system_credentials: string[];
  /** Every personal and shared key the tool uses (never their values). */
  credentials: { key: string; label: string; scope: "user" | "system"; required: boolean }[];
}

export type InviteStatus = "pending" | "accepted" | "revoked" | "expired";

export interface Invite {
  id: number;
  email: string;
  full_name: string;
  is_superuser: boolean;
  status: InviteStatus;
  created_at: string;
  expires_at: string;
  accepted_at: string | null;
  created_by_email: string | null;
}

/** Returned only when an invite is created. The token is never shown again. */
export interface InviteCreated extends Invite {
  token: string;
}

export interface InvitePreview {
  email: string;
  full_name: string;
  expires_at: string;
}

export interface TeamLink {
  id: number;
  /** The built-in service this link belongs to ("github", ...), or null for a custom link. */
  service_id: string | null;
  label: string;
  url: string;
  created_at: string;
}

export interface TeamMember {
  id: number;
  name: string;
  email: string;
  /** Ties their commits and pull requests to them. */
  github_username: string;
  /** Optional, e.g. "PM". */
  role: string;
}

export interface Team {
  id: number;
  name: string;
  links: TeamLink[];
  members: TeamMember[];
  created_at: string;
}

/** POST /teams/{id}/members/paste */
export interface MembersPasted {
  team: Team;
  added: number;
  /** Lines that weren't added, with the reason. */
  skipped: string[];
}

/** A service that can create something for each team: a GitHub repo, a Linear team, ... */
export interface TeamService {
  id: string;
  name: string;
  /** What it links to: "repository", "team", "server". */
  resource_name: string;
  summary: string;
  /** False for services that only find things (a team's server), never make them. */
  can_create: boolean;
  /** Whether the current user has the keys it needs; if not, `message` says what's missing. */
  configured: boolean;
  message: string;
  missing_user_credentials: string[];
  missing_system_credentials: string[];
}

export interface TeamServiceCreated {
  team: Team;
  message: string;
}

export type ConnectOutcome =
  "linked" | "already_linked" | "not_found" | "taken" | "not_set_up" | "error";

/** What "Find links" (POST /api/teams/{id}/connect) did for each service. */
export interface TeamConnected {
  team: Team;
  results: { service_id: string; outcome: ConnectOutcome; message: string }[];
}

/** POST /api/teams/{id}/members/find: students filled in from Linear, Coolify, GitHub. */
export interface StudentsFound {
  team: Team;
  changes: string[];
}

/** POST /api/teams/sync: links found (and private Linear teams joined) for every team. */
export interface TeamSync {
  /** False if it ran in the last ten minutes, so nothing was checked. */
  ran: boolean;
  changes: string[];
  teams: Team[];
}

/** What one service already has for a team name (GET /api/teams/lookup). */
export interface ServiceLookup {
  service_id: string;
  configured: boolean;
  found: { url: string; label: string; external_id: string } | null;
  /** Name of the workbench team `found` is already linked to, if it's taken. */
  linked_team: string | null;
  /** Why the search couldn't be done: missing keys, or the service's error. */
  error: string | null;
}

export interface TeamLookup {
  name: string;
  /** A workbench team already has this name. */
  name_taken: boolean;
  services: ServiceLookup[];
}

export interface CredentialStatus {
  key: string;
  label: string;
  description: string;
  scope: "user" | "system" | "team";
  help_url: string | null;
  placeholder: string;
  is_set: boolean;
  /** Last 4 characters of the saved value (empty for short values). */
  hint: string;
  /** False when a value is saved but can no longer be decrypted. */
  readable: boolean;
  updated_at: string | null;
}

// --- Coolify panel (api/app/modules/coolify/schemas.py) -----------------------

export type CoolifyResourceKind = "applications" | "databases" | "services";
export type CoolifyAction = "start" | "stop" | "restart" | "redeploy";
export type ServerJobKind =
  | "patch_check"
  | "patch_security"
  | "patch_all"
  | "image_scan"
  | "leftovers_scan"
  | "leftovers_remove"
  | "setup_server"
  | "proxy_config";

/** Coolify's image-scan verdict, as its Security tab shows it. */
export interface SecurityInfo {
  /** update_now | update_available | no_fix | check_needed | ok | not_checked */
  status: string;
  label: string;
  action: string;
  problem_count: number;
  exploited_count: number;
  critical_count: number;
  high_count: number;
  medium_count: number;
  eol: boolean | null;
  checked_at: string | null;
}

export interface PackageUpdate {
  package: string;
  current_version: string;
  new_version: string;
  security: boolean;
}

export interface ImageScan {
  image: string;
  error?: string;
  counts?: Record<string, number>;
  fixable?: number;
  findings?: {
    id: string;
    severity: string;
    package: string;
    version: string;
    fixed_in: string;
    url: string;
  }[];
}

export interface ServerJob {
  id: number;
  kind: ServerJobKind;
  server_uuid: string;
  server_name: string;
  status: "running" | "succeeded" | "failed";
  log: string;
  /** Patch jobs: update_count, security_count, reboot_required, updates. Scans: images.
   * Leftovers scans: items, disk, notes; removals: removed, skipped. Setup: server_uuid. */
  result: {
    update_count?: number;
    security_count?: number;
    reboot_required?: boolean;
    updates?: PackageUpdate[];
    images?: ImageScan[];
    items?: {
      kind: string;
      id: string;
      detail: string;
      group: string;
      suggested: boolean;
      note: string;
    }[];
    disk?: { type: string; size: string; reclaimable: string }[];
    notes?: string[];
    removed?: { kind: string; id: string }[];
    skipped?: { kind: string; id: string; why: string }[];
    server_uuid?: string;
    address?: string;
  } | null;
  error: string;
  started_by: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface CoolifyServer {
  uuid: string;
  name: string;
  ip: string;
  reachable: boolean | null;
  usable: boolean | null;
  image_scanning: boolean | null;
  last_patch_check: ServerJob | null;
  last_image_scan: ServerJob | null;
  running_job: ServerJob | null;
}

export interface CoolifyResource {
  kind: CoolifyResourceKind;
  uuid: string;
  name: string;
  /** e.g. "running:healthy", "exited:unhealthy" */
  status: string;
  project: string;
  environment: string;
  fqdn: string | null;
  git_repository: string | null;
  git_branch: string | null;
  security: SecurityInfo | null;
}

export interface CoolifyOverview {
  team_name: string;
  token_set: boolean;
  /** The workbench can make this team's token itself (you have a Coolify admin token). */
  auto_connect: boolean;
  dashboard_url: string | null;
  coolify_team: string | null;
  error: string | null;
  security_error: string | null;
  servers: CoolifyServer[];
  resources: CoolifyResource[];
}

export interface CoolifyActionResult {
  message: string;
  deployment_uuid: string | null;
}

/** A team server's proxy (Traefik), from GET .../servers/{uuid}/proxy. */
export interface ProxyInfo {
  type: string | null;
  status: string | null;
  /** The proxy's docker compose file; null if the token can't read it. */
  configuration: string | null;
  /** The Traefik image tag in the configuration, e.g. "v3.7". */
  traefik: string | null;
  /** The newest stable Traefik release (e.g. "v3.8.0") and its minor tag ("v3.8"). */
  latest: string | null;
  latest_minor: string | null;
  /** The last change saved from the workbench. */
  last_change: {
    at: string;
    by: string | null;
    replaced_traefik: string | null;
    can_undo: boolean;
  } | null;
}

export interface ProxySaved {
  proxy: ProxyInfo;
  message: string;
}

/** A site a container serves, as asked from the server itself. */
export interface ProxySite {
  host: string;
  /** Whether it has an https route (else it's asked over plain http). */
  https: boolean;
  /** HTTP status; null if it didn't answer. */
  status: number | null;
  /** False when it gets Traefik's default certificate (no route for the site). */
  cert_ok: boolean | null;
  /** From the proxy's access log: the last few answers, and the last good one. */
  recent: ProxyVisit[];
  last_ok: ProxyVisit | null;
}

/** The proxy container's own log, from GET .../proxy/logs. */
export interface ProxyLogs {
  logs: string;
}

/** One answer from the proxy's access log. */
export interface ProxyVisit {
  at: string;
  status: number;
  /** The Traefik route that answered; "catchall@file" means it had none for the site. */
  router: string | null;
}

/** A container the proxy routes to, from GET .../proxy/sites. */
export interface RoutedContainer {
  name: string;
  app: string | null;
  state: string;
  /** healthy / unhealthy / starting; null without a health check. */
  health: string | null;
  failing_streak: number | null;
  started_at: string | null;
  /** Whether it shares a Docker network with the proxy (null if unknown). */
  on_proxy_network: boolean | null;
  /** Its networks the proxy isn't on. */
  missing_networks: string[];
  /** Whether Traefik can send it traffic (running, healthy, on the proxy's network). */
  served: boolean;
  sites: ProxySite[];
}

export interface ProxySites {
  containers: RoutedContainer[];
  proxy_networks: string[];
  /** How far back the proxy's access log goes. */
  log_since: string | null;
}

export interface CoolifyDeployment {
  uuid: string;
  status: string;
  commit: string | null;
  commit_message: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface CoolifyDeploymentDetail extends CoolifyDeployment {
  log: { output: string; type: string }[];
}

export interface CoolifyEnv {
  uuid: string;
  key: string;
  /** null when Coolify won't show it (locked, or the token can't read secrets). */
  value: string | null;
  is_buildtime: boolean;
  is_preview: boolean;
  is_literal: boolean;
  is_multiline: boolean;
  is_shown_once: boolean;
}

export interface CoolifyFinding {
  id: string;
  title: string;
  severity: string;
  package: string;
  version: string;
  fixed_in: string;
  state: string;
  kev: boolean;
  url: string;
  image: string;
}

export interface CoolifyFindings {
  security: SecurityInfo | null;
  images: string[];
  findings: CoolifyFinding[];
  total: number;
}

export interface TeamSecurity {
  team_id: number;
  team_name: string;
  token_set: boolean;
  auto_connect: boolean;
  error: string | null;
  resources: CoolifyResource[];
  servers: CoolifyServer[];
}

export interface CoolifyAutoConnect {
  coolify_team: string;
  message: string;
}

// --- Team updates (GitHub + Linear) ------------------------------------------------

export interface PullInfo {
  number: number | null;
  title: string;
  author: string;
  /** open | merged | closed */
  state: string;
  draft: boolean;
  updated_at: string;
  url: string;
}

export interface RepoUpdates {
  full_name: string;
  /** Why it's listed: "Linked on the team card" or "Coolify deploys dev, main". */
  source: string;
  error: string | null;
  url: string | null;
  private: boolean | null;
  branch: string | null;
  pushed_at: string | null;
  open_issues: number;
  commits: { sha: string; message: string; author: string; date: string; url: string }[];
  open_pulls: PullInfo[];
  recent_merged: PullInfo[];
}

export interface LinearIssue {
  identifier: string;
  title: string;
  url: string;
  updated_at: string;
  completed_at: string | null;
  state: string;
  /** backlog | unstarted | started | completed | canceled | triage */
  state_type: string;
  assignee: string | null;
}

export interface LinearUpdates {
  error: string | null;
  name: string | null;
  key: string | null;
  url: string | null;
  counts: Record<string, number>;
  issues: LinearIssue[];
  /** A private Linear team you're not in: POST /tools/linear/teams/{id}/join adds you. */
  can_join: boolean;
}

// --- Course summary (GET /api/tools/coolify/summary) -------------------------------

export interface AppSummary {
  kind: CoolifyResourceKind;
  uuid: string;
  name: string;
  status: string;
  security: SecurityInfo | null;
}

export interface ServerSummary {
  uuid: string;
  name: string;
  ip: string;
  reachable: boolean | null;
  update_count: number | null;
  security_count: number | null;
  reboot_required: boolean | null;
  checked_at: string | null;
  job_running: boolean;
}

export interface TeamSummary {
  team_id: number;
  team_name: string;
  connected: boolean;
  error: string | null;
  apps: AppSummary[];
  servers: ServerSummary[];
  /** GitHub repositories ("owner/name") the team's apps deploy from. */
  repos: string[];
}

export interface CourseSummary {
  teams: TeamSummary[];
  generated_at: string;
}
