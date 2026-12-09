"use client";

// Report: tool checks (does each integration work right now?) and the course report,
// a Markdown write-up of every team for professors, to copy or download.

import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  Group,
  ScrollArea,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconAlertTriangle,
  IconChecklist,
  IconCopy,
  IconDownload,
  IconFileText,
} from "@tabler/icons-react";
import { useState } from "react";

import { api } from "@/lib/api";

interface ToolCheck {
  tool: string;
  outcome: "ok" | "problem" | "not_set_up";
  detail: string;
}

interface CourseReport {
  generated_at: string;
  checks: ToolCheck[];
  markdown: string;
}

const OUTCOME = {
  ok: { color: "teal", label: "Works" },
  problem: { color: "orange", label: "Problem" },
  not_set_up: { color: "gray", label: "Not set up" },
} as const;

export function ReportPage() {
  const [checks, setChecks] = useState<ToolCheck[] | null>(null);
  const [report, setReport] = useState<CourseReport | null>(null);
  const [busy, setBusy] = useState<"checks" | "report" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load(what: "checks" | "report") {
    setBusy(what);
    setError(null);
    try {
      if (what === "checks") setChecks(await api.get<ToolCheck[]>("/reports/checks"));
      else {
        const r = await api.get<CourseReport>("/reports/course");
        setReport(r);
        setChecks(r.checks);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function copy() {
    if (!report) return;
    await navigator.clipboard.writeText(report.markdown);
    notifications.show({ color: "teal", message: "Copied the report (Markdown)." });
  }

  function download() {
    if (!report) return;
    const blob = new Blob([report.markdown], { type: "text/markdown" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `course-report-${report.generated_at.slice(0, 10)}.md`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-end">
        <div>
          <Title order={2}>Report</Title>
          <Text c="dimmed">
            Check that every tool works, and write up the whole course (tool checks, weekly upkeep,
            and each team&apos;s state and recent work) for professors. Only reads.
          </Text>
        </div>
        <Group gap="xs">
          <Button
            variant="default"
            leftSection={<IconChecklist size={16} />}
            loading={busy === "checks"}
            onClick={() => load("checks")}
          >
            Run tool checks
          </Button>
          <Button
            leftSection={<IconFileText size={16} />}
            loading={busy === "report"}
            onClick={() => load("report")}
          >
            Write report
          </Button>
        </Group>
      </Group>

      {error && (
        <Alert color="red" icon={<IconAlertTriangle />}>
          {error}
        </Alert>
      )}

      {checks && (
        <Card withBorder padding={0}>
          <Table verticalSpacing="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Tool</Table.Th>
                <Table.Th>Check</Table.Th>
                <Table.Th>Details</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {checks.map((c) => (
                <Table.Tr key={c.tool}>
                  <Table.Td fw={500}>{c.tool}</Table.Td>
                  <Table.Td>
                    <Badge variant="light" color={OUTCOME[c.outcome].color}>
                      {OUTCOME[c.outcome].label}
                    </Badge>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm">{c.detail}</Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Card>
      )}

      {report && (
        <Card withBorder>
          <Group justify="space-between" mb="sm">
            <Text fw={600}>Course report</Text>
            <Group gap="xs">
              <Button
                size="xs"
                variant="default"
                leftSection={<IconCopy size={14} />}
                onClick={copy}
              >
                Copy
              </Button>
              <Button
                size="xs"
                variant="default"
                leftSection={<IconDownload size={14} />}
                onClick={download}
              >
                Download .md
              </Button>
            </Group>
          </Group>
          <ScrollArea.Autosize mah={600}>
            <Code block style={{ whiteSpace: "pre-wrap" }}>
              {report.markdown}
            </Code>
          </ScrollArea.Autosize>
        </Card>
      )}
    </Stack>
  );
}
