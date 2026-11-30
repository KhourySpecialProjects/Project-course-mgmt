"use client";

// Set up a team's server in one go (superusers): its Coolify team and token, an SSH
// key, a new DigitalOcean droplet (or an existing server), added to Coolify (which
// installs Docker and its proxy), plus DNS. Runs in the background; the log shows here.

import {
  Alert,
  Button,
  Checkbox,
  Code,
  Group,
  Modal,
  NumberInput,
  ScrollArea,
  SegmentedControl,
  Select,
  SimpleGrid,
  Skeleton,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { IconAlertTriangle, IconServer } from "@tabler/icons-react";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { ServerJob } from "@/lib/types";
import { JobStatusBadge, useJob } from "@/modules/coolify/parts";

interface Options {
  regions: { value: string; label: string }[];
  sizes: { value: string; label: string; price: number; regions: string[] }[];
  default_region: string;
  default_size: string;
  image: string;
}

const slug = (name: string) =>
  name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

export function SetupServerDialog({
  teamId,
  teamName,
  existing,
  onClose,
}: {
  teamId: number;
  teamName: string;
  /** The team's current server ("nimbus server, 137.184.197.89"), if it has one. */
  existing?: string;
  onClose: (changed: boolean) => void;
}) {
  const [mode, setMode] = useState<"new" | "existing">("new");
  const [options, setOptions] = useState<Options | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [region, setRegion] = useState("");
  const [size, setSize] = useState("");
  const [name, setName] = useState(slug(teamName));
  const [dnsName, setDnsName] = useState(slug(teamName));
  const [address, setAddress] = useState("");
  const [port, setPort] = useState<number | string>(22);
  const [user, setUser] = useState("root");
  const [tunnel, setTunnel] = useState(false);
  const [job, setJob] = useState<ServerJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    api
      .get<Options>("/tools/coolify/server-options")
      .then((o) => {
        setOptions(o);
        setRegion(o.default_region);
        setSize(o.default_size);
      })
      .catch((err) => setOptionsError(err instanceof Error ? err.message : String(err)));
  }, []);

  const sizes = (options?.sizes ?? []).filter((s) => !region || s.regions.includes(region));
  const price = sizes.find((s) => s.value === size)?.price;

  async function start() {
    setStarting(true);
    setError(null);
    try {
      setJob(
        await api.post<ServerJob>(`/tools/coolify/teams/${teamId}/setup-server`, {
          mode,
          region,
          size,
          name,
          dns_name: mode === "new" ? dnsName : "",
          address,
          port: Number(port) || 22,
          user,
          tunnel,
          another: Boolean(existing),
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setStarting(false);
    }
  }

  return (
    <Modal
      opened
      onClose={() => onClose(job !== null)}
      title={existing ? `Add a server for ${teamName}` : `Set up ${teamName}'s server`}
      size="lg"
      closeOnClickOutside={job === null}
    >
      {job ? (
        <JobProgress teamId={teamId} job={job} onClose={() => onClose(true)} />
      ) : (
        <Stack gap="sm">
          <Text size="sm" c="dimmed">
            Does everything for the team: its Coolify team (made if there isn&apos;t one) and token,
            an SSH key, the server, adding it to Coolify (which installs Docker and its proxy), and
            a DNS name. Anything that already exists is reused.
          </Text>
          {existing && (
            <Alert color="orange" icon={<IconAlertTriangle />} p="xs">
              {teamName} already has a server ({existing}). This adds another one.
            </Alert>
          )}
          <SegmentedControl
            value={mode}
            onChange={(v) => setMode(v as "new" | "existing")}
            data={[
              { value: "new", label: "New DigitalOcean droplet" },
              { value: "existing", label: "A server that's already running" },
            ]}
          />
          {mode === "new" ? (
            optionsError ? (
              <Alert color="orange" icon={<IconAlertTriangle />}>
                {optionsError}
              </Alert>
            ) : options === null ? (
              <Skeleton h={120} />
            ) : (
              <>
                <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  <Select
                    label="Region"
                    data={options.regions}
                    value={region}
                    onChange={(v) => setRegion(v ?? "")}
                    searchable
                    allowDeselect={false}
                  />
                  <Select
                    label="Size"
                    description="Defaults to what the other team servers use"
                    data={sizes.map((s) => ({ value: s.value, label: s.label }))}
                    value={size}
                    onChange={(v) => setSize(v ?? "")}
                    searchable
                    allowDeselect={false}
                  />
                </SimpleGrid>
                <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  <TextInput
                    label="Droplet name"
                    value={name}
                    onChange={(e) => setName(e.currentTarget.value)}
                  />
                  <TextInput
                    label="DNS name"
                    description="Empty for none. Needs DNS set up."
                    value={dnsName}
                    onChange={(e) => setDnsName(e.currentTarget.value)}
                  />
                </SimpleGrid>
                <Text size="xs" c="dimmed">
                  Ubuntu ({options.image}), with the team&apos;s SSH key and monitoring on, tagged
                  course-workbench.
                </Text>
              </>
            )
          ) : (
            <>
              <SimpleGrid cols={{ base: 1, sm: 3 }}>
                <TextInput
                  label="Address"
                  placeholder="203.0.113.7 or ssh.example.com"
                  value={address}
                  onChange={(e) => setAddress(e.currentTarget.value)}
                />
                <NumberInput label="SSH port" value={port} onChange={setPort} min={1} max={65535} />
                <TextInput
                  label="SSH user"
                  value={user}
                  onChange={(e) => setUser(e.currentTarget.value)}
                />
              </SimpleGrid>
              <Checkbox
                label="It's reached through a Cloudflare Tunnel (the address is the tunnel's hostname)"
                checked={tunnel}
                onChange={(e) => setTunnel(e.currentTarget.checked)}
              />
              <Text size="xs" c="dimmed">
                The server needs the team&apos;s SSH key in its authorized_keys; the log shows the
                key to add if it&apos;s new.
              </Text>
            </>
          )}
          {error && (
            <Alert color="red" icon={<IconAlertTriangle />}>
              {error}
            </Alert>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={() => onClose(false)}>
              Cancel
            </Button>
            <Button
              leftSection={<IconServer size={16} />}
              color={mode === "new" ? "orange" : undefined}
              loading={starting}
              disabled={mode === "new" ? !region || !size : !address.trim()}
              onClick={start}
            >
              {mode === "new"
                ? `${existing ? "Add another server" : "Create the server"}${price ? ` ($${price}/month)` : ""}`
                : "Add the server"}
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}

function JobProgress({
  teamId,
  job: initial,
  onClose,
}: {
  teamId: number;
  job: ServerJob;
  onClose: () => void;
}) {
  const job = useJob(teamId, initial);
  return (
    <Stack gap="sm">
      <Group gap="xs">
        <JobStatusBadge job={job} />
        <Text size="sm" c="dimmed">
          {job.status === "running"
            ? "Working; you can close this, it keeps going."
            : job.status === "succeeded"
              ? "The server is set up."
              : "It stopped. Fix the problem and run it again: done steps are skipped."}
        </Text>
      </Group>
      {job.error && (
        <Text size="sm" c="red">
          {job.error}
        </Text>
      )}
      <ScrollArea.Autosize mah={320}>
        <Code block>{job.log || "Starting..."}</Code>
      </ScrollArea.Autosize>
      <Group justify="flex-end">
        <Button onClick={onClose}>{job.status === "running" ? "Close" : "Done"}</Button>
      </Group>
    </Stack>
  );
}
