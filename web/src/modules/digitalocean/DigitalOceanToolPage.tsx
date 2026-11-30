"use client";

// DigitalOcean: the course's droplets (each team's server) and which team each one
// belongs to, plus the token the workbench uses to find and set up team servers.

import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Skeleton,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconAlertTriangle, IconRefresh } from "@tabler/icons-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { ToolKeys } from "@/components/ToolKeys";
import { ToolStatusAlert } from "@/components/ToolStatusAlert";
import { api } from "@/lib/api";
import { teamHref } from "@/lib/teamLinks";

interface Droplet {
  id: string;
  name: string;
  ip: string | null;
  region: string;
  size: string;
  status: string;
  tags: string[];
  team_id: number | null;
  team_name: string | null;
}

export function DigitalOceanToolPage() {
  const [droplets, setDroplets] = useState<Droplet[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    api
      .get<Droplet[]>(`/tools/digitalocean/droplets${version ? "?fresh=true" : ""}`)
      .then((d) => {
        if (cancelled) return;
        setDroplets(d);
        setError(null);
      })
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : String(err)));
    return () => {
      cancelled = true;
    };
  }, [version]);

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={2}>DigitalOcean</Title>
          <Text c="dimmed">
            Each team&apos;s server is a DigitalOcean droplet. The workbench finds them for the team
            cards&apos; Coolify button, and superusers set up new ones with Set up server on a
            team&apos;s Coolify tab.
          </Text>
        </div>
        <Button
          variant="default"
          leftSection={<IconRefresh size={16} />}
          onClick={() => setVersion((v) => v + 1)}
        >
          Refresh
        </Button>
      </Group>
      <ToolStatusAlert toolId="digitalocean" />

      {error ? (
        <Alert color="orange" icon={<IconAlertTriangle />}>
          {error}
        </Alert>
      ) : droplets === null ? (
        <Skeleton h={200} />
      ) : (
        <Card withBorder padding={0}>
          <Table.ScrollContainer minWidth={640}>
            <Table verticalSpacing="sm" highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Droplet</Table.Th>
                  <Table.Th>Team</Table.Th>
                  <Table.Th>Address</Table.Th>
                  <Table.Th>Size</Table.Th>
                  <Table.Th>Status</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {droplets.map((d) => (
                  <Table.Tr key={d.id}>
                    <Table.Td>
                      <Text size="sm" fw={500}>
                        {d.name}
                      </Text>
                      {d.tags.length > 0 && (
                        <Text size="xs" c="dimmed">
                          {d.tags.join(", ")}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      {d.team_id ? (
                        <Anchor
                          component={Link}
                          href={teamHref(d.team_id, "coolify", "servers")}
                          size="sm"
                        >
                          {d.team_name}
                        </Anchor>
                      ) : (
                        <Text size="sm" c="dimmed">
                          —
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm" ff="monospace">
                        {d.ip ?? "no address yet"}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">
                        {d.size} · {d.region}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Badge variant="light" color={d.status === "active" ? "teal" : "gray"}>
                        {d.status || "unknown"}
                      </Badge>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      )}
      <ToolKeys toolId="digitalocean" />
    </Stack>
  );
}
