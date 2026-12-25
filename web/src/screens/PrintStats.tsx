import { ActionIcon, Group, Select, Text } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import { pdfStatsOptions, pdfStatsQueryKey } from "../client/@tanstack/react-query.gen";
import { addPdfStat, movePdfStat, removePdfStat } from "../client/sdk.gen";
import type { StatsOut } from "../client/types.gen";
import classes from "./Print.module.css";

/** The deck's match deck statistics: the tags printed under each matchup's heading, in order. */
export function PrintStats({ deckId }: { deckId: number }) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const key = pdfStatsQueryKey({ path });
  const stats = useQuery(pdfStatsOptions({ path }));
  const shown = (data: StatsOut) => queryClient.setQueryData(key, data);
  const [failed, setFailed] = useState<unknown>(undefined);
  /** The changes run one after the other; the error shown is the last action's own. */
  const told = {
    scope: { id: `print-stats-${deckId}` },
    onMutate: () => setFailed(undefined),
    onError: (error: unknown) => setFailed(error),
  };
  const add = useMutation({
    ...told,
    mutationFn: (tag: string) => addPdfStat({ path, body: { tag }, throwOnError: true }),
    onSuccess: ({ data }) => shown(data),
  });
  const move = useMutation({
    ...told,
    mutationFn: (to: { tag: string; index: number }) =>
      movePdfStat({ path, body: to, throwOnError: true }),
    onSuccess: ({ data }) => shown(data),
  });
  const remove = useMutation({
    ...told,
    mutationFn: (tag: string) => removePdfStat({ path, query: { tag }, throwOnError: true }),
    onSuccess: ({ data }) => shown(data),
  });
  if (stats.data === undefined) {
    return stats.error === null ? null : (
      <Text size="sm" c="red" role="alert">
        {errorMessage(stats.error)}
      </Text>
    );
  }
  const { rows, options } = stats.data;
  return (
    <section aria-label="Match deck statistics">
      <h3 className={classes.heading}>Statistics</h3>
      <Text size="xs" c="dimmed" mb="xs">
        Printed under every matchup's heading, in this order.
      </Text>
      {rows.map((row, index) => (
        <div key={row.tag} className={classes.stat}>
          <div className={classes.statText}>
            <Text size="sm">{row.label}</Text>
            {row.captions.map((caption) => (
              <Text key={caption} size="xs" c="dimmed">
                {caption}
              </Text>
            ))}
          </div>
          <Group gap={2} wrap="nowrap">
            <ActionIcon
              variant="subtle"
              size="sm"
              aria-label={`Move ${row.label} up`}
              disabled={index === 0}
              onClick={() => move.mutate({ tag: row.tag, index: index - 1 })}
            >
              ↑
            </ActionIcon>
            <ActionIcon
              variant="subtle"
              size="sm"
              aria-label={`Move ${row.label} down`}
              disabled={index === rows.length - 1}
              onClick={() => move.mutate({ tag: row.tag, index: index + 1 })}
            >
              ↓
            </ActionIcon>
            <ActionIcon
              variant="subtle"
              size="sm"
              color="red"
              aria-label={`Remove ${row.label}`}
              onClick={() => remove.mutate(row.tag)}
            >
              ✕
            </ActionIcon>
          </Group>
        </div>
      ))}
      <Select
        aria-label="Add a statistic"
        placeholder="Add a statistic…"
        searchable
        value={null}
        data={options.map((option) => ({ value: option.tag, label: option.text }))}
        onChange={(tag) => tag !== null && add.mutate(tag)}
        mt="xs"
      />
      {failed !== undefined && (
        <Text size="sm" c="red" role="alert" mt="xs">
          {errorMessage(failed)}
        </Text>
      )}
    </section>
  );
}
