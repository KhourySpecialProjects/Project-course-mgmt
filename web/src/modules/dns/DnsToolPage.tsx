"use client";

// DNS: the course domain's records at DreamHost. Point names at team servers and apps.
// New apps and servers get their records automatically; this page is for the rest.

import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Select,
  Skeleton,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle, IconPlus, IconRefresh, IconTrash } from "@tabler/icons-react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/AuthProvider";
import { ToolKeys } from "@/components/ToolKeys";
import { ToolStatusAlert } from "@/components/ToolStatusAlert";
import { api } from "@/lib/api";

interface DnsRecord {
  record: string;
  type: string;
  value: string;
  editable: boolean;
  comment: string;
}

interface Records {
  zone: string;
  records: DnsRecord[];
}

const TYPES = ["A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "CAA"];
const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function DnsToolPage() {
  const { user } = useAuth();
  const [data, setData] = useState<Records | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [name, setName] = useState("");
  const [type, setType] = useState("A");
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .get<Records>("/tools/dns/records")
      .then((r) => {
        if (cancelled) return;
        setData(r);
        setError(null);
      })
      .catch((err) => !cancelled && setError(message(err)));
    return () => {
      cancelled = true;
    };
  }, [version]);

  async function add() {
    setSaving(true);
    try {
      setData(await api.post<Records>("/tools/dns/records", { name, type, value }));
      notifications.show({ color: "teal", message: `Added ${type} record for ${name || "@"}` });
      setName("");
      setValue("");
    } catch (err) {
      notifications.show({ color: "red", title: "Couldn't add the record", message: message(err) });
    } finally {
      setSaving(false);
    }
  }

  async function remove(r: DnsRecord) {
    if (!window.confirm(`Remove ${r.type} ${r.record} → ${r.value}?`)) return;
    try {
      setData(
        await api.post<Records>("/tools/dns/records/remove", {
          name: r.record,
          type: r.type,
          value: r.value,
        }),
      );
    } catch (err) {
      notifications.show({ color: "red", title: "Couldn't remove it", message: message(err) });
    }
  }

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={2}>DNS</Title>
          <Text c="dimmed">
            The course domain&apos;s records, hosted at DreamHost. New apps and team servers get
            their records automatically; add or remove anything else here.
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
      <ToolStatusAlert toolId="dns" />

      {user?.is_superuser && data && (
        <Card withBorder>
          <Group align="flex-end" gap="sm">
            <TextInput
              label="Name"
              placeholder={`app (for app.${data.zone})`}
              value={name}
              onChange={(e) => setName(e.currentTarget.value)}
              w={260}
            />
            <Select
              label="Type"
              data={TYPES}
              value={type}
              onChange={(v) => setType(v ?? "A")}
              w={110}
              allowDeselect={false}
            />
            <TextInput
              label="Points to"
              placeholder={type === "CNAME" ? "target.example.com" : "203.0.113.7"}
              value={value}
              onChange={(e) => setValue(e.currentTarget.value)}
              style={{ flex: 1 }}
              miw={200}
            />
            <Button
              leftSection={<IconPlus size={16} />}
              onClick={add}
              loading={saving}
              disabled={!value.trim()}
            >
              Add record
            </Button>
          </Group>
          <Text size="xs" c="dimmed" mt="xs">
            DreamHost can&apos;t edit a record: remove it and add the new one. Changes can take a
            few minutes to work.
          </Text>
        </Card>
      )}

      {error ? (
        <Alert color="orange" icon={<IconAlertTriangle />}>
          {error}
        </Alert>
      ) : data === null ? (
        <Skeleton h={240} />
      ) : (
        <Card withBorder padding={0}>
          <Table.ScrollContainer minWidth={640}>
            <Table highlightOnHover verticalSpacing="xs">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Name</Table.Th>
                  <Table.Th>Type</Table.Th>
                  <Table.Th>Points to</Table.Th>
                  <Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {data.records.map((r) => (
                  <Table.Tr key={`${r.record}-${r.type}-${r.value}`}>
                    <Table.Td>
                      <Text size="sm" ff="monospace">
                        {r.record}
                      </Text>
                      {r.comment && (
                        <Text size="xs" c="dimmed">
                          {r.comment}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Badge variant="light" color="gray">
                        {r.type}
                      </Badge>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm" ff="monospace" style={{ wordBreak: "break-all" }}>
                        {r.value}
                      </Text>
                    </Table.Td>
                    <Table.Td w={50}>
                      {user?.is_superuser && r.editable && (
                        <Tooltip label="Remove">
                          <ActionIcon
                            variant="subtle"
                            color="red"
                            onClick={() => remove(r)}
                            aria-label={`Remove ${r.record}`}
                          >
                            <IconTrash size={16} />
                          </ActionIcon>
                        </Tooltip>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      )}
      <ToolKeys toolId="dns" />
    </Stack>
  );
}
