import { Button, Progress, Text } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import {
  cardDataProgressOptions,
  installPdfSupportMutation,
} from "../client/@tanstack/react-query.gen";

/** How often the install's progress is asked for while it runs. */
export const POLL_MS = 1000;

/**
 * "Install PDF support": the app downloads the PDF libraries itself (Windows), with the step it
 * is on. When it is done the Print page asks again whether PDFs can be made.
 */
export function InstallPdfSupport() {
  const queryClient = useQueryClient();
  const install = useMutation(installPdfSupportMutation());
  const [message, setMessage] = useState<string | null>(null);
  const { data: progress } = useQuery({
    ...cardDataProgressOptions(),
    refetchInterval: POLL_MS,
    enabled: install.isPending,
  });

  async function run() {
    setMessage(null);
    try {
      const outcome = await install.mutateAsync({});
      if (!outcome.installed) setMessage(outcome.message);
      await queryClient.invalidateQueries();
    } catch (error) {
      setMessage(errorMessage(error));
    }
  }

  const step = progress?.step ?? null;
  const total = progress?.total ?? null;
  const known = step !== null && total !== null && total > 0;
  return (
    <div>
      <Button mt="sm" loading={install.isPending} onClick={() => void run()}>
        Install PDF support
      </Button>
      {install.isPending && (
        <div role="status">
          <Progress value={known ? (100 * step) / total : 100} animated={!known} mt="sm" />
          <Text size="sm" c="dimmed" mt={4}>
            {progress?.stage ?? "Starting"}. This takes a few minutes.
          </Text>
        </div>
      )}
      {message !== null && (
        <Text size="sm" mt="sm" role="alert">
          {message}
        </Text>
      )}
    </div>
  );
}
