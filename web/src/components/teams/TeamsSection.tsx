"use client";

// The dashboard's Teams section: an "Add team" button and one card per student
// team (see TeamCard). Teams and their links come from GET /api/teams; which
// service buttons each card gets comes from GET /api/teams/services.

import {
  Button,
  Card,
  Group,
  Modal,
  SimpleGrid,
  Skeleton,
  Stack,
  Text,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconPlus, IconRocket, IconUsersGroup } from "@tabler/icons-react";
import { useEffect, useState } from "react";

import { AddTeamDialog } from "@/components/teams/AddTeamDialog";
import { TeamCard } from "@/components/teams/TeamCard";
import { NewAppDialog } from "@/modules/coolify/NewAppDialog";
import { api } from "@/lib/api";
import type { CourseSummary, Team, TeamService, TeamSync } from "@/lib/types";
import { connectCoolifyInBackground } from "@/modules/coolify/parts";

// "Team 2" before "Team 10", ignoring case.
const byName = (a: Team, b: Team) =>
  a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" });

export function TeamsSection({
  summary,
  onTeamsChanged,
}: {
  /** Coolify's view of each team, for the status line on its card. */
  summary?: CourseSummary;
  /** Called after a team is added, so the summary can include it. */
  onTeamsChanged?: () => void;
} = {}) {
  const [teams, setTeams] = useState<Team[] | null>(null);
  const [services, setServices] = useState<TeamService[]>([]);
  const [adding, setAdding] = useState(false);
  const [newApp, setNewApp] = useState(false);
  const coolifyTeams = (teams ?? []).filter((t) => t.links.some((l) => l.service_id === "coolify"));

  useEffect(() => {
    api
      .get<Team[]>("/teams")
      .then((list) => setTeams([...list].sort(byName)))
      .catch((err: Error) => {
        setTeams([]);
        notifications.show({ color: "red", title: "Could not load teams", message: err.message });
      });
    api
      .get<TeamService[]>("/teams/services")
      .then(setServices)
      .catch(() => setServices([]));
    // Quietly link whatever was made since (e.g. a team's new Linear team, which is
    // joined if it's private). The API does this at most every ten minutes.
    api
      .post<TeamSync>("/teams/sync")
      .then((sync) => {
        if (!sync.ran || sync.changes.length === 0) return;
        setTeams([...sync.teams].sort(byName));
        onTeamsChanged?.();
      })
      .catch(() => {});
    // Runs once when the dashboard opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function upsert(team: Team) {
    setTeams((list) => [...(list ?? []).filter((t) => t.id !== team.id), team].sort(byName));
  }

  function remove(teamId: number) {
    setTeams((list) => (list ?? []).filter((t) => t.id !== teamId));
  }

  function added(team: Team) {
    upsert(team);
    setAdding(false);
    // Make the team's own Coolify token right away (if you have a Coolify admin token).
    if (team.links.some((l) => l.service_id === "coolify")) connectCoolifyInBackground(team.id);
    onTeamsChanged?.();
  }

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={3}>Teams</Title>
          <Text size="sm" c="dimmed">
            Each student team&apos;s repository, Linear team, Coolify server, and other links.
            Dashed buttons haven&apos;t been set up yet: click one to set it up, or use Find links
            in a team&apos;s menu.
          </Text>
        </div>
        <Group gap="xs">
          {coolifyTeams.length > 0 && (
            <Button
              variant="default"
              leftSection={<IconRocket size={16} />}
              onClick={() => setNewApp(true)}
            >
              New app
            </Button>
          )}
          <Button leftSection={<IconPlus size={16} />} onClick={() => setAdding(true)}>
            Add team
          </Button>
        </Group>
      </Group>
      {newApp && <NewAppDialog opened onClose={() => setNewApp(false)} teams={coolifyTeams} />}

      {teams === null ? (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} h={96} />
          ))}
        </SimpleGrid>
      ) : teams.length === 0 ? (
        <Card withBorder padding="xl" style={{ borderStyle: "dashed" }}>
          <Stack align="center" gap="xs">
            <IconUsersGroup size={32} stroke={1.5} />
            <Text fw={500}>No teams yet</Text>
            <Text size="sm" c="dimmed" ta="center">
              Type a team&apos;s name and its GitHub repository, Linear team, and Coolify server are
              found for you (and anything missing can be created).
            </Text>
            <Button
              variant="light"
              leftSection={<IconPlus size={16} />}
              mt="xs"
              onClick={() => setAdding(true)}
            >
              Add team
            </Button>
          </Stack>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
          {teams.map((t) => (
            <TeamCard
              key={t.id}
              team={t}
              services={services}
              summary={summary?.teams.find((s) => s.team_id === t.id)}
              onChange={upsert}
              onDeleted={remove}
            />
          ))}
        </SimpleGrid>
      )}

      <Modal opened={adding} onClose={() => setAdding(false)} title="Add team" size="lg">
        <AddTeamDialog services={services} onAdded={added} />
      </Modal>
    </Stack>
  );
}
