"use client";

// A team server's proxy (Traefik, which Coolify runs in front of every app on the
// server): its status and configuration, a one-click switch to the newest Traefik
// version, Save / Save and restart, Restart, and Undo last change. Superusers can
// change it; everyone else can look.

import {
  Alert,
  Badge,
  Button,
  Code,
  Group,
  Loader,
  Modal,
  ScrollArea,
  Stack,
  Table,
  Text,
  Textarea,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconAlertTriangle,
  IconArrowBackUp,
  IconArrowUp,
  IconDeviceFloppy,
  IconFileText,
  IconRefresh,
  IconWorldCheck,
} from "@tabler/icons-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "@/components/AuthProvider";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type {
  CoolifyActionResult,
  CoolifyServer,
  ProxyInfo,
  ProxyLogs,
  ProxySaved,
  ProxySites,
  RoutedContainer,
} from "@/lib/types";
import { errorMessage } from "@/modules/coolify/parts";

/** Why Traefik isn't sending a container traffic. */
function skipReason(c: RoutedContainer) {
  if (c.state !== "running") return c.state;
  if (c.health && c.health !== "healthy") {
    const streak = c.failing_streak ? `, ${c.failing_streak} failed checks in a row` : "";
    return `${c.health}${streak}`;
  }
  if (c.on_proxy_network === false) return "not on the proxy's network";
  return "skipped";
}

/** Its sites only reach Coolify's catch-all: Traefik has no working route for it. */
function hasNoRoute(c: RoutedContainer) {
  return (
    c.sites.length > 0 &&
    c.sites.every((s) => s.cert_ok === false || s.recent.at(-1)?.router?.startsWith("catchall"))
  );
}

function SitesTable({ data }: { data: ProxySites }) {
  if (!data.containers.length) {
    return (
      <Text size="sm" c="dimmed">
        No containers on this server have a route in the proxy.
      </Text>
    );
  }
  const unhealthy = data.containers.some(
    (c) => c.state !== "running" || (c.health && c.health !== "healthy"),
  );
  const offNetwork = data.containers.filter((c) => c.on_proxy_network === false);
  const noRoute = data.containers.some((c) => c.served && hasNoRoute(c));
  return (
    <Stack gap={4}>
      {data.log_since && (
        <Text size="xs" c="dimmed">
          The proxy&apos;s access log goes back to {formatDateTime(data.log_since)}.
        </Text>
      )}
      <Table fz="sm" verticalSpacing={4}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Container</Table.Th>
            <Table.Th>Traefik</Table.Th>
            <Table.Th>Sites</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {data.containers.map((c) => (
            <Table.Tr key={c.name}>
              <Table.Td>
                <Text size="sm">{c.app ?? c.name}</Text>
                <Text size="xs" c="dimmed">
                  {c.app ? `${c.name} · ` : ""}
                  {c.started_at ? `up since ${formatDateTime(c.started_at)}` : c.state}
                </Text>
              </Table.Td>
              <Table.Td miw={90}>
                {c.served && hasNoRoute(c) ? (
                  <Tooltip label="Traefik has no working route for it; Proxy logs says why">
                    <Text size="sm" fw={600} c="red">
                      no route
                    </Text>
                  </Tooltip>
                ) : c.served ? (
                  <Text size="sm" fw={600} c="teal">
                    serves it
                  </Text>
                ) : (
                  <Text size="sm" fw={600} c="red">
                    skips it: {skipReason(c)}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>
                <Stack gap={2}>
                  {c.sites.map((s) => (
                    <Stack key={s.host} gap={0}>
                      <Group gap={6} wrap="nowrap">
                        <Badge
                          size="sm"
                          variant="light"
                          style={{ flexShrink: 0, overflow: "visible" }}
                          color={s.status && s.status < 400 && s.cert_ok !== false ? "teal" : "red"}
                        >
                          {s.status ?? "no answer"}
                        </Badge>
                        <Text size="xs">
                          {s.host}
                          {!s.https && " (http only)"}
                        </Text>
                        {s.cert_ok === false && (
                          <Text size="xs" c="red">
                            Traefik&apos;s default certificate
                          </Text>
                        )}
                      </Group>
                      <Text size="xs" c="dimmed">
                        {s.last_ok
                          ? `last good answer ${formatDateTime(s.last_ok.at)} (${s.last_ok.status})`
                          : s.recent.length
                            ? "no good answer in the proxy's log"
                            : "no visits in the proxy's log"}
                        {s.recent.length > 0 &&
                          ` · recent: ${s.recent.map((v) => v.status).join(", ")}`}
                      </Text>
                    </Stack>
                  ))}
                </Stack>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {unhealthy && (
        <Text size="xs" c="dimmed">
          Traefik leaves out containers that aren&apos;t running or whose health check isn&apos;t
          passing. That&apos;s the app, not the proxy: check its logs or redeploy it.
        </Text>
      )}
      {offNetwork.length > 0 && (
        <Text size="xs" c="dimmed">
          The proxy isn&apos;t on {offNetwork.map((c) => c.missing_networks.join(", ")).join(", ")},
          so Traefik can&apos;t reach {offNetwork.map((c) => c.app ?? c.name).join(", ")}. Coolify
          connects it when the app is deployed (or when the proxy starts).
        </Text>
      )}
      {noRoute && (
        <Text size="xs" c="dimmed">
          A 503 with Traefik&apos;s default certificate means Traefik has no working route for that
          site; Coolify&apos;s catch-all answers instead.
        </Text>
      )}
    </Stack>
  );
}

const TRAEFIK_IMAGE = /^(\s*image:\s*['"]?traefik:)([\w.-]+)(['"]?[ \t]*)$/m;

/** The configuration with its Traefik image set to `tag` (e.g. "v3.8"). */
function withTraefikTag(configuration: string, tag: string) {
  return configuration.replace(TRAEFIK_IMAGE, (_, head, _old, tail) => `${head}${tag}${tail}`);
}

/** "v3.7" → [3, 7]; null for tags like "latest". */
function minor(tag: string | null): [number, number] | null {
  const m = tag?.match(/^v?(\d+)\.(\d+)/);
  return m ? [Number(m[1]), Number(m[2])] : null;
}

function isNewer(latest: string | null, current: string | null) {
  const a = minor(latest);
  const b = minor(current);
  return !!a && !!b && (a[0] > b[0] || (a[0] === b[0] && a[1] > b[1]));
}

interface Pending {
  title: string;
  body: string;
  label: string;
  run: () => Promise<void>;
}

/** Render only while open: each opening starts fresh and loads the proxy. */
export function ProxyDialog({
  teamId,
  server,
  onClose,
}: {
  teamId: number;
  server: CoolifyServer;
  onClose: () => void;
}) {
  const { user } = useAuth();
  const canEdit = !!user?.is_superuser;
  const url = `/tools/coolify/teams/${teamId}/servers/${server.uuid}/proxy`;
  const [info, setInfo] = useState<ProxyInfo | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [sites, setSites] = useState<ProxySites | null>(null);
  const [checking, setChecking] = useState(false);
  const [sitesError, setSitesError] = useState<string | null>(null);
  const [logs, setLogs] = useState<string | null>(null);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const open = useRef(true);

  async function loadLogs() {
    setLoadingLogs(true);
    try {
      const r = await api.get<ProxyLogs>(`${url}/logs?lines=200`);
      // Traefik colours its log for terminals; drop the colour codes.
      const plain = r.logs.replace(new RegExp(String.fromCharCode(27) + "\\[[0-9;]*m", "g"), "");
      if (open.current)
        setLogs(plain.trim() || "(The proxy hasn't logged anything since it started.)");
    } catch (err) {
      setLogs(errorMessage(err));
    } finally {
      setLoadingLogs(false);
    }
  }

  async function checkSites() {
    setChecking(true);
    setSitesError(null);
    try {
      const r = await api.get<ProxySites>(`${url}/sites`);
      if (open.current) setSites(r);
    } catch (err) {
      setSitesError(errorMessage(err));
    } finally {
      setChecking(false);
    }
  }

  const show = useCallback((p: ProxyInfo) => {
    setInfo(p);
    setDraft(p.configuration ?? "");
  }, []);

  useEffect(() => {
    open.current = true;
    api
      .get<ProxyInfo>(url)
      .then(show)
      .catch((err) => setError(errorMessage(err)));
    return () => {
      open.current = false;
    };
  }, [url, show]);

  /** After a restart, check the proxy until it's running again (up to about a minute). */
  async function watchRestart() {
    setRestarting(true);
    try {
      for (let i = 0; i < 20 && open.current; i++) {
        await new Promise((r) => setTimeout(r, 3000));
        const p = await api.get<ProxyInfo>(url);
        setInfo(p);
        if (i >= 1 && p.status === "running") {
          notifications.show({ color: "teal", title: server.name, message: "Proxy is running." });
          void checkSites();
          return;
        }
      }
      if (open.current) {
        setError("The proxy hasn't reported running yet. Check again in a minute, or undo.");
      }
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setRestarting(false);
    }
  }

  async function act(run: () => Promise<{ message: string; restarted: boolean }>) {
    setBusy(true);
    setError(null);
    try {
      const { message, restarted } = await run();
      notifications.show({ color: "teal", title: server.name, message });
      if (restarted) void watchRestart();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
      setPending(null);
    }
  }

  const save = (restart: boolean) =>
    act(async () => {
      const r = await api.put<ProxySaved>(url, { configuration: draft, restart });
      show(r.proxy);
      return { message: r.message, restarted: restart };
    });

  const undo = () =>
    act(async () => {
      const r = await api.post<ProxySaved>(`${url}/undo`);
      show(r.proxy);
      return { message: r.message, restarted: true };
    });

  const restart = () =>
    act(async () => {
      const r = await api.post<CoolifyActionResult>(`${url}/restart`);
      return { message: r.message, restarted: true };
    });

  const blip = `All of this team's apps on ${server.name} go through the proxy, so they're unreachable for a few seconds while it restarts.`;
  const changed = info !== null && draft !== (info.configuration ?? "");
  const draftTag = TRAEFIK_IMAGE.exec(draft)?.[2] ?? null;
  const upgrade =
    info?.latest_minor && isNewer(info.latest_minor, draftTag) ? info.latest_minor : null;
  const statusColor = info?.status === "running" ? "teal" : info?.status ? "red" : "gray";

  return (
    <Modal opened onClose={onClose} title={`${server.name}: proxy`} size="xl">
      {!info && !error ? (
        <Loader size="sm" />
      ) : (
        <Stack gap="sm">
          {info && (
            <Group gap="xs">
              <Badge color={statusColor} variant="light">
                {restarting ? "restarting…" : (info.status ?? "unknown")}
              </Badge>
              <Text size="sm">
                {info.type === "TRAEFIK" ? "Traefik" : (info.type ?? "No proxy")}
                {info.traefik ? ` ${info.traefik}` : ""}
              </Text>
              {info.latest && (
                <Text size="sm" c="dimmed">
                  · newest Traefik release: {info.latest}
                </Text>
              )}
            </Group>
          )}

          {info && (
            <Stack gap={6}>
              <Group gap="xs">
                <Button
                  size="compact-xs"
                  variant="default"
                  leftSection={<IconWorldCheck size={14} />}
                  loading={checking}
                  onClick={checkSites}
                >
                  {sites ? "Check sites again" : "Check sites"}
                </Button>
                <Button
                  size="compact-xs"
                  variant="default"
                  leftSection={<IconFileText size={14} />}
                  loading={loadingLogs}
                  onClick={loadLogs}
                >
                  Proxy logs
                </Button>
                <Text size="xs" c="dimmed">
                  Which apps the proxy serves, whether their sites answer, and why not
                </Text>
              </Group>
              {sitesError && (
                <Text size="xs" c="red">
                  {sitesError}
                </Text>
              )}
              {sites && <SitesTable data={sites} />}
              {logs !== null && (
                <ScrollArea.Autosize mah={240} type="auto">
                  <Code block fz={11} style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>
                    {logs}
                  </Code>
                </ScrollArea.Autosize>
              )}
            </Stack>
          )}

          {info?.last_change && (
            <Group gap="xs">
              <Text size="xs" c="dimmed">
                Last changed here {formatDateTime(info.last_change.at)}
                {info.last_change.by ? ` by ${info.last_change.by}` : ""}
                {info.last_change.replaced_traefik
                  ? ` (it was Traefik ${info.last_change.replaced_traefik})`
                  : ""}
              </Text>
              {canEdit && info.last_change.can_undo && (
                <Button
                  size="compact-xs"
                  variant="subtle"
                  leftSection={<IconArrowBackUp size={14} />}
                  disabled={busy || restarting}
                  onClick={() =>
                    setPending({
                      title: "Undo the last change?",
                      body: `Puts back the configuration from before ${formatDateTime(info.last_change!.at)} and restarts the proxy. ${blip}`,
                      label: "Undo and restart",
                      run: undo,
                    })
                  }
                >
                  Undo last change
                </Button>
              )}
            </Group>
          )}

          {error && (
            <Alert color="red" icon={<IconAlertTriangle />}>
              {error}
            </Alert>
          )}

          {info && info.configuration === null && (
            <Text size="sm" c="dimmed">
              Coolify didn&apos;t return the configuration (the team&apos;s token may need the
              read:sensitive permission).
            </Text>
          )}

          {info?.configuration !== null && info !== null && (
            <Textarea
              label="Configuration (docker compose)"
              value={draft}
              onChange={(e) => setDraft(e.currentTarget.value)}
              readOnly={!canEdit}
              autosize
              minRows={12}
              maxRows={24}
              spellCheck={false}
              styles={{
                input: { fontFamily: "var(--mantine-font-family-monospace)", fontSize: 12 },
              }}
            />
          )}

          {pending ? (
            <Alert color="yellow" icon={<IconAlertTriangle />} title={pending.title}>
              <Stack gap="xs">
                <Text size="sm">{pending.body}</Text>
                <Group gap="xs">
                  <Button size="xs" color="yellow" loading={busy} onClick={() => pending.run()}>
                    {pending.label}
                  </Button>
                  <Button
                    size="xs"
                    variant="default"
                    disabled={busy}
                    onClick={() => setPending(null)}
                  >
                    Cancel
                  </Button>
                </Group>
              </Stack>
            </Alert>
          ) : (
            canEdit &&
            info?.configuration != null && (
              <Group justify="space-between">
                <Group gap="xs">
                  {upgrade && (
                    <Button
                      size="xs"
                      variant="light"
                      leftSection={<IconArrowUp size={14} />}
                      onClick={() => setDraft(withTraefikTag(draft, upgrade))}
                    >
                      Use Traefik {upgrade}
                    </Button>
                  )}
                  {changed && (
                    <Button
                      size="xs"
                      variant="subtle"
                      color="gray"
                      onClick={() => setDraft(info.configuration ?? "")}
                    >
                      Discard edits
                    </Button>
                  )}
                </Group>
                <Group gap="xs">
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<IconRefresh size={14} />}
                    disabled={busy || restarting}
                    onClick={() =>
                      setPending({
                        title: "Restart the proxy?",
                        body: blip,
                        label: "Restart proxy",
                        run: restart,
                      })
                    }
                  >
                    Restart proxy
                  </Button>
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<IconDeviceFloppy size={14} />}
                    disabled={!changed || busy || restarting}
                    loading={busy && !pending}
                    onClick={() => save(false)}
                  >
                    Save
                  </Button>
                  <Button
                    size="xs"
                    disabled={!changed || busy || restarting}
                    onClick={() =>
                      setPending({
                        title: "Save and restart the proxy?",
                        body: `${draftTag && draftTag !== info.traefik ? `Switches Traefik from ${info.traefik} to ${draftTag}. ` : ""}The current configuration is kept, so you can undo. ${blip}`,
                        label: "Save and restart",
                        run: () => save(true),
                      })
                    }
                  >
                    Save and restart
                  </Button>
                </Group>
              </Group>
            )
          )}
          {canEdit && changed && !pending && (
            <Text size="xs" c="dimmed">
              Saving alone doesn&apos;t change the running proxy; it takes effect on the next
              restart.
            </Text>
          )}
        </Stack>
      )}
    </Modal>
  );
}
