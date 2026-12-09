"use client";

// What a leftovers scan found on a server: unused networks, stopped containers and
// stacks, unused volumes, and Dokploy's remains, grouped, with the suggested ones
// ticked. Superusers can remove what's ticked (checked again on the server first).

import {
  Alert,
  Badge,
  Button,
  Checkbox,
  Group,
  ScrollArea,
  Stack,
  Switch,
  Table,
  Text,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconInfoCircle, IconTrash } from "@tabler/icons-react";
import { useState } from "react";

import { useAuth } from "@/components/AuthProvider";
import { api } from "@/lib/api";
import type { ServerJob } from "@/lib/types";

interface Leftover {
  kind: string;
  id: string;
  detail: string;
  group: string;
  suggested: boolean;
  note: string;
}

const key = (i: { kind: string; id: string }) => `${i.kind}:${i.id}`;

export function LeftoversView({
  teamId,
  serverUuid,
  job,
  onStarted,
}: {
  teamId: number;
  serverUuid: string;
  job: ServerJob;
  /** A removal job was started. */
  onStarted: (job: ServerJob) => void;
}) {
  const { user } = useAuth();
  const items: Leftover[] = job.result?.items ?? [];
  const disk = job.result?.disk ?? [];
  const notes = job.result?.notes ?? [];
  const [picked, setPicked] = useState<string[]>(items.filter((i) => i.suggested).map(key));
  const [removing, setRemoving] = useState(false);
  const [autoNetworks, setAutoNetworks] = useState(false);
  const groups = [...new Set(items.map((i) => i.group))];

  async function remove() {
    const chosen = items.filter((i) => picked.includes(key(i)));
    if (!window.confirm(`Remove ${chosen.length} item(s) from ${job.server_name}?`)) return;
    setRemoving(true);
    try {
      onStarted(
        await api.post<ServerJob>(
          `/tools/coolify/teams/${teamId}/servers/${serverUuid}/leftovers/remove`,
          { items: chosen.map((i) => ({ kind: i.kind, id: i.id })) },
        ),
      );
    } catch (err) {
      notifications.show({
        color: "red",
        message: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setRemoving(false);
    }
  }

  async function toggleAutoNetworks(on: boolean) {
    setAutoNetworks(on);
    try {
      await api.put(`/tools/coolify/teams/${teamId}/servers/${serverUuid}/cleanup-settings`, {
        delete_unused_networks: on,
        delete_unused_volumes: false,
      });
      notifications.show({
        message: on
          ? "Coolify's scheduled Docker cleanup now also removes unused networks."
          : "Coolify's scheduled cleanup leaves networks alone.",
      });
    } catch (err) {
      setAutoNetworks(!on);
      notifications.show({
        color: "red",
        message: err instanceof Error ? err.message : String(err),
      });
    }
  }

  return (
    <Stack gap="sm">
      {disk.length > 0 && (
        <Group gap="md">
          {disk.map((d) => (
            <Text key={d.type} size="xs" c="dimmed">
              {d.type}: {d.size} ({d.reclaimable} reclaimable)
            </Text>
          ))}
        </Group>
      )}
      {notes.map((n) => (
        <Alert key={n} color="blue" icon={<IconInfoCircle />} p="xs">
          <Text size="sm">{n}</Text>
        </Alert>
      ))}
      {items.length === 0 ? (
        <Text size="sm">Nothing left over on this server.</Text>
      ) : (
        <ScrollArea.Autosize mah={380}>
          <Checkbox.Group value={picked} onChange={setPicked}>
            <Table fz="sm" verticalSpacing={4}>
              <Table.Tbody>
                {groups.map((g) => (
                  <GroupRows key={g} title={g} items={items.filter((i) => i.group === g)} />
                ))}
              </Table.Tbody>
            </Table>
          </Checkbox.Group>
        </ScrollArea.Autosize>
      )}
      {user?.is_superuser && (
        <Group justify="space-between">
          <Switch
            size="sm"
            label="Also remove unused networks in Coolify's daily cleanup"
            checked={autoNetworks}
            onChange={(e) => toggleAutoNetworks(e.currentTarget.checked)}
          />
          {items.length > 0 && (
            <Button
              color="red"
              leftSection={<IconTrash size={16} />}
              disabled={picked.length === 0}
              loading={removing}
              onClick={remove}
            >
              Remove {picked.length} selected
            </Button>
          )}
        </Group>
      )}
    </Stack>
  );
}

function GroupRows({ title, items }: { title: string; items: Leftover[] }) {
  return (
    <>
      <Table.Tr>
        <Table.Td colSpan={3}>
          <Text fw={600} size="sm" mt="xs">
            {title}
          </Text>
        </Table.Td>
      </Table.Tr>
      {items.map((i) => (
        <Table.Tr key={key(i)}>
          <Table.Td w={30}>
            <Checkbox value={key(i)} aria-label={`Remove ${i.id}`} />
          </Table.Td>
          <Table.Td>
            <Group gap={6} wrap="nowrap">
              <Badge size="xs" variant="light" color="gray">
                {i.kind}
              </Badge>
              <Text size="sm" ff="monospace" style={{ wordBreak: "break-all" }}>
                {i.id}
              </Text>
            </Group>
            {i.note && (
              <Text size="xs" c="orange">
                {i.note}
              </Text>
            )}
          </Table.Td>
          <Table.Td>
            <Text size="xs" c="dimmed">
              {i.detail}
            </Text>
          </Table.Td>
        </Table.Tr>
      ))}
    </>
  );
}
