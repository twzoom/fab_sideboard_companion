import { Alert, Badge, Button, Group, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useBlocker, useParams } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { errorMessage } from "../api";
import { deckOptions } from "../client/@tanstack/react-query.gen";
import type { DeckOut, FlagOut, MetricOut } from "../client/types.gen";
import { useUnsavedAsk } from "../frame/unsavedChanges";
import { useLeaveWarning } from "../frame/useLeaveWarning";
import classes from "./Deck.module.css";
import { DeckCards, useTagEdit } from "./DeckCards";
import { DeckEquipment } from "./DeckEquipment";
import { DeckSettings } from "./DeckSettings";
import { LeaveDialog } from "./LeaveDialog";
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
  // Keyed: a draft belongs to one deck.
  return <OpenDeck key={deck.deck_id} deck={deck} />;
}

function OpenDeck({ deck }: { deck: DeckOut }) {
  const editing = useDeckEdit(deck.deck_id);
  const { edit } = editing;
  const tagEdit = useTagEdit(deck.deck_id);
  const [settings, setSettings] = useState(false);
  const leaving = useLeaving(editing);
  return (
    <>
      <Metrics metrics={edit?.metrics ?? deck.metrics} />
      <Group mb="sm" justify="flex-end">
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
      <div className={classes.columns}>
        {/* Nothing goes above the card list after an edit: a row must not move under the pointer. */}
        <div className={classes.main}>
          {edit !== undefined && (
            <DeckCards deckId={deck.deck_id} edit={edit} editing={editing} tagEdit={tagEdit} />
          )}
          <SaveBar editing={editing} />
        </div>
        <aside className={classes.aside} aria-label="Equipment, tags and checks">
          {edit !== undefined && <DeckEquipment edit={edit} editing={editing} />}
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
          {tagEdit.error !== null && (
            <Alert color="red" mb="sm" role="alert">
              {errorMessage(tagEdit.error)}
            </Alert>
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
          {deck.loadout_pick !== null && (
            <Alert color="yellow" mb="md">
              {PICK_TEXT[deck.loadout_pick]}
            </Alert>
          )}
          <TagOrders deckId={deck.deck_id} />
          <Flags flags={deck.flags} />
        </aside>
      </div>
      <DeckSettings deck={deck} opened={settings} onClose={() => setSettings(false)} />
      {leaving}
    </>
  );
}

/**
 * Ask before unsaved changes are dropped: on leaving the tab, before an update and (the
 * browser's own question) on closing the page. Returns the open question.
 */
function useLeaving(editing: ReturnType<typeof useDeckEdit>) {
  const { edit } = editing;
  const dirty = edit?.dirty === true;
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  const pending = useRef<{ updating: boolean; done: (go: boolean) => void } | null>(null);
  const [asking, setAsking] = useState(false);
  const answer = (go: boolean) => {
    const question = pending.current;
    pending.current = null;
    setAsking(false);
    question?.done(go);
  };
  const ask = (updating: boolean) => {
    pending.current?.done(false);
    return new Promise<boolean>((done) => {
      pending.current = { updating, done };
      setAsking(true);
    });
  };
  const save = async () => {
    // The Save bar and the problems already say what is missing.
    if (edit?.can_save !== true) return answer(false);
    const updating = pending.current?.updating === true;
    const saved = await editing.saveNow();
    // A save that waits for review can't be followed by an update.
    answer(saved !== null && !(updating && saved.pending));
  };
  useBlocker({
    shouldBlockFn: async ({ current, next }) =>
      dirtyRef.current && next.pathname !== current.pathname && !(await ask(false)),
    enableBeforeUnload: false,
  });
  useUnsavedAsk(dirty ? ask : null);
  useLeaveWarning(dirty);
  if (!asking) return null;
  return (
    <LeaveDialog
      busy={editing.busy}
      onSave={() => void save()}
      onDiscard={() => void editing.discardNow().then(() => answer(true))}
      onStay={() => answer(false)}
    />
  );
}

/** Always there, so that it never pops up over a row; its buttons wait for a change. */
function SaveBar({ editing }: { editing: ReturnType<typeof useDeckEdit> }) {
  const { edit } = editing;
  const changed = edit !== undefined && (edit.can_save || edit.dirty);
  let text = "";
  if (changed) {
    text =
      edit.missing.length > 0
        ? `Pick ${edit.missing.join(", ")} to save.`
        : "Saves your changes. If a matchup would change, it waits for your review.";
  }
  return (
    <Group className={classes.bar} mt="sm" wrap="nowrap" role="region" aria-label="Unsaved changes">
      <Button flex="none" onClick={editing.save} disabled={edit?.can_save !== true || editing.busy}>
        Save
      </Button>
      <Button
        flex="none"
        variant="default"
        onClick={editing.cancel}
        disabled={!changed || editing.busy}
      >
        Cancel
      </Button>
      {/* One line: a taller bar would cover the row above it. */}
      <Text size="sm" c="dimmed" truncate title={text} miw={0}>
        {text}
      </Text>
    </Group>
  );
}

function Metrics({ metrics }: { metrics: MetricOut[] }) {
  return (
    <div className={classes.metrics}>
      {metrics.map((metric) => (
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
