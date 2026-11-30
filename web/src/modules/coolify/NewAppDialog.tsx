"use client";

// New app: one form for everything Coolify asks for, run for one team or every team in a
// class activity. For each team the API picks its repository, project, and server, uses
// its GitHub App for private repos, sets the variables, adds DNS for the domain, and
// deploys. Teams run one after another, each with its own result.

import {
  Alert,
  Anchor,
  Badge,
  Button,
  Checkbox,
  Collapse,
  Group,
  Loader,
  Modal,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Textarea,
} from "@mantine/core";
import { IconAlertTriangle, IconCheck, IconRocket, IconX } from "@tabler/icons-react";
import Link from "next/link";
import { useState } from "react";

import { api } from "@/lib/api";
import { teamHref } from "@/lib/teamLinks";

type RepoSource = "project" | "card" | "url";

interface AppCreated {
  team_id: number;
  app_uuid: string;
  name: string;
  repository: string;
  source: string;
  domain: string | null;
  deployment_uuid: string | null;
  already_existed: boolean;
  notes: string[];
}

type Result =
  | { state: "waiting" }
  | { state: "running" }
  | { state: "done"; app: AppCreated }
  | { state: "failed"; error: string };

const BUILD_PACKS = [
  { value: "nixpacks", label: "Nixpacks (detects the language)" },
  { value: "railpack", label: "Railpack" },
  { value: "dockerfile", label: "Dockerfile" },
  { value: "dockercompose", label: "Docker Compose" },
  { value: "static", label: "Static site" },
];

export function NewAppDialog({
  opened,
  onClose,
  teams,
  only,
}: {
  opened: boolean;
  onClose: () => void;
  /** Teams that can get the app (connected to Coolify). */
  teams: { id: number; name: string }[];
  /** Just this team (from its Coolify tab); otherwise all teams are ticked. */
  only?: number;
}) {
  const [name, setName] = useState("activity");
  const [repoSource, setRepoSource] = useState<RepoSource>("project");
  const [repoUrl, setRepoUrl] = useState("");
  const [branch, setBranch] = useState("main");
  const [buildPack, setBuildPack] = useState("nixpacks");
  const [port, setPort] = useState("3000");
  const [domain, setDomain] = useState("");
  const [composeService, setComposeService] = useState("");
  const [project, setProject] = useState("Class activities");
  const [environment, setEnvironment] = useState("production");
  const [env, setEnv] = useState("");
  const [buildEnv, setBuildEnv] = useState("");
  const [deploy, setDeploy] = useState(true);
  const [more, setMore] = useState(false);
  const [picked, setPicked] = useState<number[]>(only ? [only] : teams.map((t) => t.id));
  const [results, setResults] = useState<Record<number, Result>>({});
  const [running, setRunning] = useState(false);

  const started = Object.keys(results).length > 0;
  const allPicked = picked.length === teams.length;

  async function run() {
    setRunning(true);
    const body = {
      name,
      repo_source: repoSource,
      repo_url: repoUrl,
      branch,
      build_pack: buildPack,
      port,
      domain,
      compose_service: composeService,
      project,
      environment,
      env,
      build_env: buildEnv,
      deploy,
    };
    setResults(Object.fromEntries(picked.map((id) => [id, { state: "waiting" }])));
    for (const id of picked) {
      setResults((r) => ({ ...r, [id]: { state: "running" } }));
      try {
        const app = await api.post<AppCreated>(`/tools/coolify/teams/${id}/apps`, body);
        setResults((r) => ({ ...r, [id]: { state: "done", app } }));
      } catch (err) {
        const error = err instanceof Error ? err.message : String(err);
        setResults((r) => ({ ...r, [id]: { state: "failed", error } }));
      }
    }
    setRunning(false);
  }

  function close() {
    if (running) return;
    setResults({});
    onClose();
  }

  const teamName = (id: number) => teams.find((t) => t.id === id)?.name ?? `Team ${id}`;

  return (
    <Modal opened={opened} onClose={close} title="New app" size="lg">
      {started ? (
        <Stack gap="sm">
          {picked.map((id) => {
            const r = results[id] ?? { state: "waiting" };
            return (
              <Stack key={id} gap={2}>
                <Group gap="xs" wrap="nowrap">
                  {r.state === "running" ? (
                    <Loader size={14} />
                  ) : r.state === "done" ? (
                    <IconCheck size={16} color="var(--mantine-color-teal-6)" />
                  ) : r.state === "failed" ? (
                    <IconX size={16} color="var(--mantine-color-red-6)" />
                  ) : (
                    <Text size="xs" c="dimmed" w={16}>
                      ·
                    </Text>
                  )}
                  <Anchor component={Link} href={teamHref(id, "coolify", "apps")} fw={500}>
                    {teamName(id)}
                  </Anchor>
                  {r.state === "done" && (
                    <Text size="sm" c="dimmed" truncate>
                      {r.app.already_existed
                        ? "already had it"
                        : `${r.app.name} from ${r.app.repository}${r.app.deployment_uuid ? ", deploying" : ""}`}
                    </Text>
                  )}
                  {r.state === "done" && r.app.source === "github-app" && (
                    <Badge size="xs" variant="light">
                      private repo
                    </Badge>
                  )}
                </Group>
                {r.state === "failed" && (
                  <Text size="sm" c="red" ml={24}>
                    {r.error}
                  </Text>
                )}
                {r.state === "done" &&
                  r.app.notes.map((n) => (
                    <Text key={n} size="xs" c="dimmed" ml={24}>
                      {n}
                    </Text>
                  ))}
                {r.state === "done" && r.app.domain && (
                  <Anchor href={r.app.domain} target="_blank" size="xs" ml={24}>
                    {r.app.domain}
                  </Anchor>
                )}
              </Stack>
            );
          })}
          <Group justify="flex-end" mt="sm">
            <Button onClick={close} disabled={running}>
              {running ? "Working…" : "Done"}
            </Button>
          </Group>
        </Stack>
      ) : (
        <Stack gap="sm">
          <TextInput
            label="App name"
            description="{team} becomes each team's name, e.g. before-dawn"
            value={name}
            onChange={(e) => setName(e.currentTarget.value)}
            required
          />
          <div>
            <Text size="sm" fw={500} mb={4}>
              Repository
            </Text>
            <SegmentedControl
              fullWidth
              value={repoSource}
              onChange={(v) => setRepoSource(v as RepoSource)}
              data={[
                { value: "project", label: "Each team's project" },
                { value: "card", label: "Repo on each card" },
                { value: "url", label: "Another repo" },
              ]}
            />
            {repoSource === "url" && (
              <TextInput
                mt="xs"
                placeholder="https://github.com/org/{team}-activity or org/starter-app"
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.currentTarget.value)}
              />
            )}
          </div>
          <SimpleGrid cols={{ base: 1, sm: 3 }}>
            <TextInput
              label="Branch"
              value={branch}
              onChange={(e) => setBranch(e.currentTarget.value)}
            />
            <Select
              label="Build pack"
              data={BUILD_PACKS}
              value={buildPack}
              onChange={(v) => setBuildPack(v ?? "nixpacks")}
              allowDeselect={false}
            />
            <TextInput label="Port" value={port} onChange={(e) => setPort(e.currentTarget.value)} />
          </SimpleGrid>
          <SimpleGrid cols={{ base: 1, sm: buildPack === "dockercompose" ? 2 : 1 }}>
            <TextInput
              label="Domain"
              description="Optional. Gets a DNS record automatically when DNS is set up."
              placeholder="https://{team}-activity.cs4535.cloud"
              value={domain}
              onChange={(e) => setDomain(e.currentTarget.value)}
            />
            {buildPack === "dockercompose" && (
              <TextInput
                label="Compose service for the domain"
                placeholder="web"
                value={composeService}
                onChange={(e) => setComposeService(e.currentTarget.value)}
              />
            )}
          </SimpleGrid>
          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Textarea
              label="Environment variables"
              description="One per line: NAME=value"
              placeholder={"DATABASE_URL=postgres://...\nNODE_ENV=production"}
              autosize
              minRows={3}
              value={env}
              onChange={(e) => setEnv(e.currentTarget.value)}
              styles={{ input: { fontFamily: "monospace" } }}
            />
            <Textarea
              label="Build variables"
              description="Only while building: NAME=value"
              placeholder="NEXT_PUBLIC_API_URL=https://..."
              autosize
              minRows={3}
              value={buildEnv}
              onChange={(e) => setBuildEnv(e.currentTarget.value)}
              styles={{ input: { fontFamily: "monospace" } }}
            />
          </SimpleGrid>
          <Anchor component="button" size="sm" onClick={() => setMore((v) => !v)}>
            {more ? "Fewer options" : "Project and environment"}
          </Anchor>
          <Collapse expanded={more}>
            <SimpleGrid cols={{ base: 1, sm: 2 }}>
              <TextInput
                label="Coolify project"
                description="Made in each team's Coolify if it's missing"
                value={project}
                onChange={(e) => setProject(e.currentTarget.value)}
              />
              <TextInput
                label="Environment"
                value={environment}
                onChange={(e) => setEnvironment(e.currentTarget.value)}
              />
            </SimpleGrid>
          </Collapse>
          <Checkbox
            label="Deploy right away"
            checked={deploy}
            onChange={(e) => setDeploy(e.currentTarget.checked)}
          />

          {!only && (
            <div>
              <Group justify="space-between" mb={4}>
                <Text size="sm" fw={500}>
                  Teams
                </Text>
                <Anchor
                  component="button"
                  size="xs"
                  onClick={() => setPicked(allPicked ? [] : teams.map((t) => t.id))}
                >
                  {allPicked ? "None" : "All"}
                </Anchor>
              </Group>
              <Checkbox.Group value={picked.map(String)} onChange={(v) => setPicked(v.map(Number))}>
                <SimpleGrid cols={{ base: 2, sm: 3 }} spacing={6}>
                  {teams.map((t) => (
                    <Checkbox key={t.id} value={String(t.id)} label={t.name} />
                  ))}
                </SimpleGrid>
              </Checkbox.Group>
              {teams.length === 0 && (
                <Alert color="orange" icon={<IconAlertTriangle />} mt="xs">
                  No team is connected to Coolify yet.
                </Alert>
              )}
            </div>
          )}

          <Group justify="flex-end" mt="sm">
            <Button variant="default" onClick={close}>
              Cancel
            </Button>
            <Button
              leftSection={<IconRocket size={16} />}
              onClick={run}
              disabled={
                !name.trim() || picked.length === 0 || (repoSource === "url" && !repoUrl.trim())
              }
            >
              {only
                ? deploy
                  ? "Create and deploy"
                  : "Create"
                : `Create for ${picked.length} team${picked.length === 1 ? "" : "s"}`}
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
