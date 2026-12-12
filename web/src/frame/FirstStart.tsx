import { Button, Progress, Text, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../api";
import {
  cardDataProgressOptions,
  updateCardDataMutation,
} from "../client/@tanstack/react-query.gen";
import classes from "./Frame.module.css";

/** How often the download's progress is asked for while it runs. */
export const POLL_MS = 1000;

/**
 * The first start: the card data was never downloaded, so it is fetched now, with its progress,
 * and the app opens when it is there. A failure says why and offers a new try.
 */
export function FirstStart() {
  const queryClient = useQueryClient();
  const fetchData = useMutation(updateCardDataMutation());
  const [failure, setFailure] = useState<string | null>(null);
  const started = useRef(false);
  const sawRunning = useRef(false);
  // Always asked: a reload (or a second start of the app) during the download shows its progress
  // instead of starting a second download.
  const { data: progress } = useQuery({
    ...cardDataProgressOptions(),
    refetchInterval: POLL_MS,
  });
  const running = fetchData.isPending || progress?.running === true;

  async function run() {
    setFailure(null);
    try {
      const outcome = await fetchData.mutateAsync({});
      if (outcome.status === "failed") {
        setFailure(outcome.message);
        return;
      }
      // The card data is there: every answer so far was without it.
      await queryClient.invalidateQueries();
    } catch (error) {
      setFailure(errorMessage(error));
    }
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: reacts to the answers about the download only
  useEffect(() => {
    if (progress === undefined || fetchData.isPending) return;
    if (progress.running) {
      sawRunning.current = true;
    } else if (sawRunning.current) {
      // A download of another page ended: the card data is there, or the status says why not.
      sawRunning.current = false;
      void queryClient.invalidateQueries();
    } else if (!started.current) {
      started.current = true;
      void run();
    }
  }, [progress]);

  const step = progress?.step ?? null;
  const total = progress?.total ?? null;
  const known = step !== null && total !== null && total > 0;
  return (
    <main className={classes.content}>
      <Title order={1}>Getting the card data</Title>
      <Text my="sm">
        The card data of Flesh and Blood is downloaded once, on the first start. This takes a few
        minutes and needs an internet connection.
      </Text>
      {running && (
        <div role="status">
          <Progress value={known ? (100 * step) / total : 100} animated={!known} mt="sm" />
          <Text size="sm" c="dimmed" mt={4}>
            {progress?.stage ?? "Starting"}
            {step !== null && !known ? ` (${step})` : ""}
          </Text>
        </div>
      )}
      {failure !== null && (
        <div role="alert">
          <Text my="sm">{failure}</Text>
          <Button onClick={() => void run()}>Try again</Button>
        </div>
      )}
    </main>
  );
}
