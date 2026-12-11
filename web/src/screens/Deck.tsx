import { Alert, Badge, Button, Group, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import { deckOptions } from "../client/@tanstack/react-query.gen";
import type { DeckOut, FlagOut } from "../client/types.gen";
import classes from "./Deck.module.css";
import { DeckCards } from "./DeckCards";
import { DeckEquipment } from "./DeckEquipment";
import { DeckSettings } from "./DeckSettings";
import { TagOrders } from "./TagOrders";
import { useDeckEdit } from "./useDeckEdit";

const PICK_TEXT = {
  open: "The main-deck equipment is more than the slots hold: the default loadout still needs a pick.",
  stale: "The saved default loadout no longer applies: it needs a new pick.",
};

const FLAG_COLORS = { error: "red", warning: "yellow", info: "blue" } as const;

/** A deck's cards, equipment and tags: the cards and equipment are edited as a draft. */
export function Deck() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  const { data: deck } = useQuery(deckOptions({ path: { deck_id: Number(deckId) } }));
  // The frame shows an unreadable deck's problem and has no page for it.
  if (deck === undefined || deck.problem !== null) return null;
  return <OpenDeck deck={deck} />;
}

function OpenDeck({ deck }: { deck: DeckOut }) {
  const editing = useDeckEdit(deck.deck_id);
  const { edit } = editing;
  const [settings, setSettings] = useState(false);
  return (
    <>
      <Metrics deck={deck} />
      <Group mb="sm" justify="space-between">
        <Text size="sm" c="dimmed">
          {edit?.count_line}
        </Text>
        <Button
          variant="default"
          size="xs"
          onClick={() => setSettings(true)}
          disabled={edit?.dirty === true}
          title={edit?.dirty === true ? "Save or cancel your changes first" : undefined}
        >
          Deck settings
        </Button>
      </Group>
      {editing.saved !== null && (
        <Alert color="green" mb="sm" role="status">
          {editing.saved.message}
        </Alert>
      )}
      {edit?.notice != null && (
        <Alert color="yellow" mb="sm">
          {edit.notice}
        </Alert>
      )}
      {editing.error !== undefined && (
        <Alert color="red" mb="sm" role="alert">
          {errorMessage(editing.error)}
        </Alert>
      )}
      {edit !== undefined && (edit.can_save || edit.dirty) && (
        <Group className={classes.bar} mb="sm" role="region" aria-label="Unsaved changes">
          <Button onClick={editing.save} disabled={!edit.can_save || editing.busy}>
            Save
          </Button>
          <Button variant="default" onClick={editing.cancel} disabled={editing.busy}>
            Cancel
          </Button>
          <Text size="sm" c="dimmed">
            {edit.missing.length > 0
              ? `Pick ${edit.missing.join(", ")} to save.`
              : "Saves your changes. If a matchup would change, it waits for your review."}
          </Text>
        </Group>
      )}
      {edit?.problems.map((problem) => (
        <Text key={problem} size="sm" c="red" mb={4}>
          {problem}
        </Text>
      ))}
      {edit?.left_out.map((line) => (
        <Alert key={line} color="yellow" mb="sm">
          {line}
        </Alert>
      ))}
      <div className={classes.columns}>
        {edit !== undefined && <DeckCards deckId={deck.deck_id} edit={edit} editing={editing} />}
        <aside className={classes.aside} aria-label="Equipment, tags and checks">
          {deck.loadout_pick !== null && (
            <Alert color="yellow" mb="md">
              {PICK_TEXT[deck.loadout_pick]}
            </Alert>
          )}
          {edit !== undefined && <DeckEquipment edit={edit} editing={editing} />}
          <TagOrders deckId={deck.deck_id} />
          <Flags flags={deck.flags} />
        </aside>
      </div>
      <DeckSettings deck={deck} opened={settings} onClose={() => setSettings(false)} />
    </>
  );
}

function Metrics({ deck }: { deck: DeckOut }) {
  return (
    <div className={classes.metrics}>
      {deck.metrics.map((metric) => (
        <div key={metric.label}>
          <Text size="sm" c="dimmed">
            {metric.label}
          </Text>
          <Title order={2} size={26}>
            {metric.value}
          </Title>
          {metric.caption !== "" && (
            <Text size="xs" c="dimmed">
              {metric.caption}
            </Text>
          )}
        </div>
      ))}
    </div>
  );
}

function Flags({ flags }: { flags: FlagOut[] }) {
  if (flags.length === 0) return null;
  return (
    <section aria-label="Checks">
      <Title order={3} size="sm" className={classes.zoneTitle}>
        Checks
      </Title>
      {flags.map((flag) => (
        <Text key={flag.fingerprint} size="sm" mb={6}>
          <Badge color={FLAG_COLORS[flag.level]} variant="light" mr={8}>
            {flag.level}
          </Badge>
          {flag.message}
        </Text>
      ))}
    </section>
  );
}
