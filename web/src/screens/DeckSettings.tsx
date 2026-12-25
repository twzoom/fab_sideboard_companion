import { Button, Group, Modal, Select, Text, TextInput } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import {
  deckQueryKey,
  decksQueryKey,
  deleteDeckMutation,
} from "../client/@tanstack/react-query.gen";
import { renameDeck, setSplitMode, setTurnOrder } from "../client/sdk.gen";
import type { DeckOut, PdfSplitMode, TurnOrder } from "../client/types.gen";
import { forgetDeck } from "../deckQueries";

const TURN_ORDERS: { value: TurnOrder; label: string }[] = [
  { value: "no_preference", label: "No preference" },
  { value: "first", label: "Go first" },
  { value: "second", label: "Go second" },
];

const SPLIT_MODES: { value: PdfSplitMode; label: string }[] = [
  { value: "infer", label: "Infer it again from the PDF's matchups" },
  { value: "keep", label: "Keep the saved split" },
];

/** The deck's settings, each saved when changed; delete asks first. */
export function DeckSettings({
  deck,
  opened,
  onClose,
}: {
  deck: DeckOut;
  opened: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState(deck.name);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const path = { deck_id: deck.deck_id };
  const changed = () => queryClient.invalidateQueries({ queryKey: deckQueryKey({ path }) });
  /** The error shown is the last action's own. */
  const told = {
    onMutate: () => setError(undefined),
    onError: (failed: unknown) => setError(failed),
  };
  const rename = useMutation({
    ...told,
    mutationFn: () => renameDeck({ path, body: { name }, throwOnError: true }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: decksQueryKey() });
      return changed();
    },
  });
  const turn = useMutation({
    ...told,
    mutationFn: (turn_order: TurnOrder) =>
      setTurnOrder({ path, body: { turn_order }, throwOnError: true }),
    onSuccess: changed,
  });
  const split = useMutation({
    ...told,
    mutationFn: (split_mode: PdfSplitMode) =>
      setSplitMode({ path, body: { split_mode }, throwOnError: true }),
    onSuccess: changed,
  });
  const remove = useMutation({
    ...deleteDeckMutation(),
    ...told,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: decksQueryKey() });
      await navigate({ to: "/decks" });
      forgetDeck(queryClient, deck.deck_id);
    },
  });
  return (
    <Modal opened={opened} onClose={onClose} title="Deck settings">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          rename.mutate();
        }}
      >
        <Group align="flex-end" wrap="nowrap" mb="sm">
          <TextInput
            label="Name"
            value={name}
            onChange={(event) => setName(event.currentTarget.value)}
            style={{ flex: 1 }}
          />
          <Button type="submit" disabled={name.trim() === deck.name} loading={rename.isPending}>
            Rename
          </Button>
        </Group>
      </form>
      <Select
        label="Turn order by default"
        data={TURN_ORDERS}
        value={deck.turn_order}
        allowDeselect={false}
        onChange={(value) => value !== null && turn.mutate(value as TurnOrder)}
        mb="sm"
      />
      <Select
        label="When updating from a PDF, the main and sideboard split"
        data={SPLIT_MODES}
        value={deck.split_mode}
        allowDeselect={false}
        onChange={(value) => value !== null && split.mutate(value as PdfSplitMode)}
        mb="sm"
      />
      <Text size="sm" mb="md">
        Fabrary link:{" "}
        {deck.link === null ? (
          <Text span c="dimmed">
            none (an export that carries one sets it)
          </Text>
        ) : (
          deck.link
        )}
      </Text>
      {error !== undefined && (
        <Text size="sm" c="red" role="alert" mb="sm">
          {errorMessage(error)}
        </Text>
      )}
      {asking ? (
        <>
          <Text size="sm" mb="sm">
            This deletes the deck with its versions and matchups. It can't be undone.
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setAsking(false)}>
              Keep deck
            </Button>
            <Button color="red" loading={remove.isPending} onClick={() => remove.mutate({ path })}>
              Delete deck
            </Button>
          </Group>
        </>
      ) : (
        <Button variant="subtle" color="red" onClick={() => setAsking(true)}>
          Delete deck…
        </Button>
      )}
    </Modal>
  );
}
