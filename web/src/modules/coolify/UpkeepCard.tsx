"use client";

// Weekly upkeep, on the Security page: when it runs and what it does, Run now, and
// what the recent runs found. Checks every team's servers for updates (installing
// security updates only if turned on), optionally runs Docker cleanup, and checks
// backups and who has access. Superusers change it; everyone can read it.

import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  Select,
  Stack,
  Switch,
  Text,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle, IconPlayerPlay } from "@tabler/icons-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/AuthProvider";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { teamHref } from "@/lib/teamLinks";

interface Finding {
  level: "red" | "orange" | "gray" | "ok";
  text: string;
}

interface UpkeepTeam {
  team_id: number;
  team_name: string;
  servers: {
    name: string;
    updates?: number;
    security?: number;
    reboot?: boolean;
    installed?: boolean;
    cleaned?: boolean;
    error?: string;
  }[];
  backups: Finding[];
  access: Finding[];
  errors: string[];
}

interface RunBrief {
  id: number;
  trigger: string;
  status: "running" | "succeeded" | "failed";
  started_at: string;
  finished_at: string | null;
}

interface RunRead extends RunBrief {
  summary: { teams?: UpkeepTeam[]; error?: string };
}

interface Upkeep {
  enabled: boolean;
  weekday: number;
  hour: number;
  timezone: string;
  install_security_updates: boolean;
  docker_cleanup: boolean;
  next_run_at: string | null;
  run_as: string | null;
  runs: RunBrief[];
}

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const COLORS = { red: "red", orange: "orange", gray: "gray", ok: "teal" } as const;

export function UpkeepCard() {
  const { user } = useAuth();
  const [data, setData] = useState<Upkeep | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<RunRead | null>(null);
  const [version, setVersion] = useState(0);
  const canEdit = Boolean(user?.is_superuser);

  useEffect(() => {
    let cancelled = false;
    api
      .get<Upkeep>("/upkeep")
      .then((d) => !cancelled && setData(d))
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : String(err)));
    return () => {
      cancelled = true;
    };
  }, [version]);

  // While a run is going, check back now and then.
  const running = data?.runs.some((r) => r.status === "running");
  useEffect(() => {
    if (!running) return;
    const timer = setTimeout(() => setVersion((v) => v + 1), 5000);
    return () => clearTimeout(timer);
  }, [running, data]);

  async function save(changes: Partial<Upkeep>) {
    if (!data) return;
    const next = { ...data, ...changes };
    setData(next);
    try {
      setData(
        await api.put<Upkeep>("/upkeep", {
          enabled: next.enabled,
          weekday: next.weekday,
          hour: next.hour,
          timezone: next.timezone,
          install_security_updates: next.install_security_updates,
          docker_cleanup: next.docker_cleanup,
        }),
      );
    } catch (err) {
      notifications.show({
        color: "red",
        message: err instanceof Error ? err.message : String(err),
      });
      setVersion((v) => v + 1);
    }
  }

  async function runNow() {
    try {
      await api.post("/upkeep/run");
      notifications.show({ message: "Upkeep is running; the results show here when it's done." });
      setVersion((v) => v + 1);
    } catch (err) {
      notifications.show({
        color: "red",
        message: err instanceof Error ? err.message : String(err),
      });
    }
  }

  async function open(run: RunBrief) {
    setShown(await api.get<RunRead>(`/upkeep/runs/${run.id}`));
  }

  if (error) {
    return (
      <Alert color="orange" icon={<IconAlertTriangle />}>
        {error}
      </Alert>
    );
  }
  if (!data) return null;

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Group justify="space-between" align="flex-start">
          <div>
            <Title order={4}>Weekly upkeep</Title>
            <Text size="sm" c="dimmed">
              Every team&apos;s servers (update check, or installing security updates if you turn
              that on), Docker cleanup if on, database backups, and who has access that isn&apos;t
              on the roster. Results go to Needs attention and the report.
            </Text>
          </div>
          {canEdit && (
            <Button
              size="xs"
              leftSection={<IconPlayerPlay size={14} />}
              onClick={runNow}
              disabled={running}
            >
              Run now
            </Button>
          )}
        </Group>
        <Group gap="md" align="flex-end">
          <Switch
            label="Run every week"
            checked={data.enabled}
            disabled={!canEdit}
            onChange={(e) => save({ enabled: e.currentTarget.checked })}
          />
          <Select
            size="xs"
            w={140}
            data={DAYS.map((d, i) => ({ value: String(i), label: d }))}
            value={String(data.weekday)}
            disabled={!canEdit}
            allowDeselect={false}
            onChange={(v) => save({ weekday: Number(v) })}
          />
          <Select
            size="xs"
            w={110}
            data={Array.from({ length: 24 }, (_, h) => ({
              value: String(h),
              label: `${String(h).padStart(2, "0")}:00`,
            }))}
            value={String(data.hour)}
            disabled={!canEdit}
            allowDeselect={false}
            onChange={(v) => save({ hour: Number(v) })}
          />
          <Text size="xs" c="dimmed">
            {data.timezone}
            {data.next_run_at ? ` · next ${formatDateTime(data.next_run_at)}` : ""}
            {data.run_as ? ` · runs with ${data.run_as}'s keys` : ""}
          </Text>
        </Group>
        <Group gap="lg">
          <Switch
            size="sm"
            color="orange"
            label="Install security updates (not just check)"
            description="Docker updates restart the team's containers briefly. Never reboots."
            checked={data.install_security_updates}
            disabled={!canEdit}
            onChange={(e) => save({ install_security_updates: e.currentTarget.checked })}
          />
          <Switch
            size="sm"
            label="Run Docker cleanup"
            checked={data.docker_cleanup}
            disabled={!canEdit}
            onChange={(e) => save({ docker_cleanup: e.currentTarget.checked })}
          />
        </Group>
        {data.runs.length > 0 && (
          <Group gap="xs">
            <Text size="sm" fw={500}>
              Recent runs:
            </Text>
            {data.runs.map((r) => (
              <Badge
                key={r.id}
                variant="light"
                color={r.status === "succeeded" ? "teal" : r.status === "failed" ? "red" : "blue"}
                style={{ cursor: "pointer" }}
                onClick={() => open(r)}
              >
                {formatDateTime(r.started_at)}
                {r.status === "running" ? " · running" : ""}
              </Badge>
            ))}
          </Group>
        )}
      </Stack>

      <Modal
        opened={shown !== null}
        onClose={() => setShown(null)}
        title={shown ? `Upkeep · ${formatDateTime(shown.started_at)}` : ""}
        size="lg"
      >
        {shown?.summary.error && <Text c="red">{shown.summary.error}</Text>}
        <Stack gap="md">
          {(shown?.summary.teams ?? []).map((t) => (
            <Stack key={t.team_id} gap={4}>
              <Anchor component={Link} href={teamHref(t.team_id, "coolify", "servers")} fw={600}>
                {t.team_name}
              </Anchor>
              {t.errors.map((e) => (
                <Text key={e} size="sm" c="orange">
                  {e}
                </Text>
              ))}
              {t.servers.map((s) => (
                <Text key={s.name} size="sm">
                  Server {s.name}:{" "}
                  {s.error
                    ? s.error
                    : `${s.security ?? 0} security / ${s.updates ?? 0} updates${s.installed ? " (security updates installed)" : ""}${s.reboot ? ", needs a reboot" : ""}${s.cleaned ? ", cleaned up" : ""}`}
                </Text>
              ))}
              {[...t.backups, ...t.access].map((f) => (
                <Group key={f.text} gap={6} wrap="nowrap">
                  <Badge size="xs" variant="light" color={COLORS[f.level]}>
                    {f.level === "ok" ? "ok" : f.level === "red" ? "urgent" : "check"}
                  </Badge>
                  <Text size="sm">{f.text}</Text>
                </Group>
              ))}
            </Stack>
          ))}
        </Stack>
      </Modal>
    </Card>
  );
}
