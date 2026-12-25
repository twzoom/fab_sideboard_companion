import { Alert, Button, Checkbox, Group, Modal, ScrollArea, Stack, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import { matchupGridOptions } from "../client/@tanstack/react-query.gen";
import type { CardOut, GridOut } from "../client/types.gen";
import { planId } from "./useGridEdits";
import { planRef } from "./usePlanEdits";
import { useShare } from "./useShare";

/** What a change of copies is called: "Bring in 2 Card" or "Take out 1 Card". */
export function swapTitle(card: CardOut, change: number): string {
  return `${change > 0 ? "Bring in" : "Take out"} ${Math.abs(change)} ${card.name}`;
}

/** The plans whose played copies of the card are the default plus `change`. */
function alreadyThere(grid: GridOut, card: CardOut, change: number): Set<string> {
  const row = grid.rows.find(
    (found) => found.card.name === card.name && found.card.pitch === card.pitch,
  );
  const same = new Set<string>();
  if (row === undefined) return same;
  grid.columns.forEach((column, index) => {
    if ((row.now[index] ?? 0) - row.start === change) same.add(planId(planRef(column.plan)));
  });
  return same;
}

/**
 * "Use in more matchups": pick the matchups (or a whole group of heroes) that should make the
 * same swap. They then share it, so it can be changed in one place.
 */
export function ShareDialog({
  deckId,
  card,
  change,
  onClose,
}: {
  deckId: number;
  card: CardOut;
  change: number;
  onClose: () => void;
}) {
  const grid = useQuery(matchupGridOptions({ path: { deck_id: deckId } }));
  const share = useShare(deckId);
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const data = grid.data;
  const chosen =
    picked ?? (data === undefined ? new Set<string>() : alreadyThere(data, card, change));

  function toggle(ids: string[], on: boolean) {
    const next = new Set(chosen);
    for (const id of ids) {
      if (on) next.add(id);
      else next.delete(id);
    }
    setPicked(next);
  }

  function save() {
    if (data === undefined) return;
    const plans = data.columns
      .filter((column) => chosen.has(planId(planRef(column.plan))))
      .map((column) => column.plan);
    setError(undefined);
    share.mutateAsync({ card, change, plans }).then(onClose, setError);
  }

  return (
    <Modal opened onClose={onClose} title={swapTitle(card, change)} size="lg">
      <Text size="sm" c="dimmed" mb="sm">
        Choose every matchup that should do this. They then share it, so you can change it in one
        place later.
      </Text>
      {grid.error !== null && data === undefined && (
        <Alert color="red" role="alert">
          {errorMessage(grid.error)}
        </Alert>
      )}
      {data !== undefined && (
        <Stack gap="sm">
          <ScrollArea.Autosize mah={280}>
            <Stack gap={4}>
              {data.columns.map((column) => {
                const id = planId(planRef(column.plan));
                return (
                  <Checkbox
                    key={id}
                    label={column.label}
                    checked={chosen.has(id)}
                    onChange={(event) => toggle([id], event.currentTarget.checked)}
                  />
                );
              })}
            </Stack>
          </ScrollArea.Autosize>
          {data.groups.length > 0 && (
            <div>
              <Text size="sm" c="dimmed" mb={4}>
                Or every hero that is:
              </Text>
              <Group gap={6} role="group" aria-label="Groups of heroes">
                {data.groups.map((group) => {
                  const ids = group.plans.map((plan) => planId(planRef(plan)));
                  const all = ids.every((id) => chosen.has(id));
                  return (
                    <Button
                      key={`${group.kind}|${group.name}`}
                      size="compact-xs"
                      radius="xl"
                      variant={all ? "filled" : "default"}
                      aria-pressed={all}
                      onClick={() => toggle(ids, !all)}
                    >
                      {group.name}
                    </Button>
                  );
                })}
              </Group>
            </div>
          )}
        </Stack>
      )}
      {error !== undefined && (
        <Alert color="red" mt="sm" role="alert">
          {errorMessage(error)}
        </Alert>
      )}
      <Group justify="flex-end" mt="md">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button
          disabled={data === undefined || chosen.size === 0 || share.isPending}
          onClick={save}
        >
          Use in these matchups
        </Button>
      </Group>
    </Modal>
  );
}
