"use client";

import { Alert, Button, Skeleton, Text } from "@mantine/core";
import { IconAlertTriangle } from "@tabler/icons-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/AuthProvider";
import { api } from "@/lib/api";
import { apiKeysPath } from "@/lib/paths";
import type { ToolStatus } from "@/lib/types";

/** Says what a tool still needs (GET /api/tools/<id>/status); nothing once it's configured. */
export function ToolStatusAlert({ toolId }: { toolId: string }) {
  const { user } = useAuth();
  const [status, setStatus] = useState<ToolStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<ToolStatus>(`/tools/${toolId}/status`)
      .then(setStatus)
      .catch((e: Error) => setError(e.message));
  }, [toolId]);

  if (error)
    return (
      <Alert color="red" title="Could not load status">
        {error}
      </Alert>
    );
  if (!status) return <Skeleton h={60} />;

  // Superusers can add shared keys too; everyone else only their own.
  const canAddMissing =
    status.missing_user_credentials.length > 0 ||
    (user?.is_superuser && status.missing_system_credentials.length > 0);

  // Nothing to say once it's set up: the keys' SAVED badges show that.
  if (status.configured) return null;
  return (
    <Alert color="yellow" icon={<IconAlertTriangle />} title="Not configured yet">
      <Text size="sm">{status.message}</Text>
      {canAddMissing && (
        <Button component={Link} href={apiKeysPath(user)} size="xs" mt="sm" variant="white">
          Add API key
        </Button>
      )}
    </Alert>
  );
}
