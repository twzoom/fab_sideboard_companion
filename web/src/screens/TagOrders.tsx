import { ActionIcon, Button, Group, Modal, Text, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import { deckTagsOptions, deckTagsQueryKey } from "../client/@tanstack/react-query.gen";
import { moveRankedCard } from "../client/sdk.gen";
import type { RankingRowOut } from "../client/types.gen";
import { CombinedTags } from "./CombinedTags";
import classes from "./Deck.module.css";

/** The tags that rank cards; one opens the order of its cards, set here. */
export function TagOrders({ deckId }: { deckId: number }) {
  const { data } = useQuery(deckTagsOptions({ path: { deck_id: deckId } }));
  const [open, setOpen] = useState<string | null>(null);
  if (data === undefined || data.options.length === 0) return null;
  const mine = data.options.filter((o) => o.kind === "lock" || o.kind === "role");
  const automatic = data.options.filter((o) => o.kind === "inferred");
  const button = (o: (typeof data.options)[number]) => (
    <Button key={o.tag} variant="default" size="compact-sm" onClick={() => setOpen(o.tag)}>
      {o.label}
    </Button>
  );
  const option = data.options.find((o) => o.tag === open);
  const ranking = data.rankings.find((r) => r.tag === open);
  return (
    <section aria-label="Tags">
      <Title order={3} size="sm" className={classes.zoneTitle}>
        Tags
      </Title>
      <Text size="sm" c="dimmed" mb={6}>
        Tags group cards, so a swap can say "bring in 2 allies". Click one to set which cards go
        first.
      </Text>
      <Group gap={6}>{mine.map(button)}</Group>
      <CombinedTags deckId={deckId} tags={data} onOrder={setOpen} />
      {automatic.length > 0 && (
        <details className={classes.automatic}>
          <summary>Automatic tags ({automatic.length})</summary>
          <Group gap={6} mt={6}>
            {automatic.map(button)}
          </Group>
        </details>
      )}
      <Modal
        opened={option !== undefined}
        onClose={() => setOpen(null)}
        title={option === undefined ? "" : `Order of ${option.label}`}
      >
        {ranking !== undefined && <Order deckId={deckId} tag={ranking.tag} rows={ranking.rows} />}
      </Modal>
    </section>
  );
}

function Order({ deckId, tag, rows }: { deckId: number; tag: string; rows: RankingRowOut[] }) {
  const queryClient = useQueryClient();
  const move = useMutation({
    mutationFn: ({ row, index }: { row: RankingRowOut; index: number }) =>
      moveRankedCard({
        path: { deck_id: deckId },
        body: { tag, name: row.key.name, pitch: row.key.pitch, index },
        throwOnError: true,
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: deckTagsQueryKey({ path: { deck_id: deckId } }) }),
  });
  return (
    <>
      <Text size="sm" c="dimmed" mb="sm">
        The first card is brought in first.
      </Text>
      {move.isError && (
        <Text size="sm" c="red" role="alert" mb="sm">
          {errorMessage(move.error)}
        </Text>
      )}
      <ol className={classes.order}>
        {rows.map((row, at) => (
          <li key={`${row.key.name}|${row.key.pitch}`}>
            <span>{row.key.name}</span>
            <ActionIcon
              variant="default"
              size="sm"
              aria-label={`Move ${row.key.name} up`}
              disabled={at === 0 || move.isPending}
              onClick={() => move.mutate({ row, index: at - 1 })}
            >
              ↑
            </ActionIcon>
            <ActionIcon
              variant="default"
              size="sm"
              aria-label={`Move ${row.key.name} down`}
              disabled={at === rows.length - 1 || move.isPending}
              onClick={() => move.mutate({ row, index: at + 1 })}
            >
              ↓
            </ActionIcon>
          </li>
        ))}
      </ol>
    </>
  );
}
