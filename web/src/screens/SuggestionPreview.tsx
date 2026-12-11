import {
  Alert,
  Badge,
  Button,
  Group,
  Loader,
  Modal,
  SegmentedControl,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { useEffect, useState } from "react";
import { errorMessage } from "../api";
import type {
  CardCountOut,
  EntryOut,
  PreviewOut,
  SideOut,
  SuggestionOut,
} from "../client/types.gen";
import classes from "./SharedRules.module.css";
import { planId } from "./useGridEdits";
import { planRef } from "./usePlanEdits";
import { previewOf, type useSharedRuleEdits } from "./useSharedRules";

function Cards({ cards, kind }: { cards: CardCountOut[]; kind: "In" | "Out" }) {
  if (cards.length === 0) return null;
  return (
    <div className={kind === "In" ? classes.in : classes.out}>
      {kind}: {cards.map(({ card, count }) => `${count} ${card.name}`).join(", ")}
    </div>
  );
}

function Side({ title, side }: { title: string; side: SideOut }) {
  return (
    <div>
      <b>{title}</b>
      <Cards cards={side.outs} kind="Out" />
      <Cards cards={side.ins} kind="In" />
      <div>
        {side.match_deck_count} cards
        {side.new_flags.map((flag) => (
          <Text key={flag.message} span size="xs" c="yellow" ml={6}>
            new: {flag.message}
          </Text>
        ))}
      </div>
    </div>
  );
}

function Entry({
  entry,
  keep,
  onChange,
}: {
  entry: EntryOut;
  keep: boolean;
  onChange: (keep: boolean) => void;
}) {
  return (
    <div className={classes.entry}>
      <Group justify="space-between">
        <Group gap="xs">
          <b>{entry.label}</b>
          {!entry.in_pattern && (
            <Badge variant="light" color="gray">
              not in the pattern
            </Badge>
          )}
        </Group>
        <SegmentedControl
          size="xs"
          aria-label={`${entry.label}: use the rule or keep it`}
          value={keep ? "keep" : "use"}
          data={[
            { value: "use", label: "Use the rule" },
            { value: "keep", label: "Keep as it is" },
          ]}
          onChange={(value) => onChange(value === "keep")}
        />
      </Group>
      <div className={classes.sides}>
        <Side title="Now" side={entry.now} />
        <Side title="With the rule" side={entry.after} />
      </div>
    </div>
  );
}

/**
 * What accepting a suggestion would change, matchup by matchup: use the rule there, or keep the
 * matchup as it is. Nothing is saved before Apply. A suggestion that asks for a group name
 * asks it first.
 */
export function SuggestionPreview({
  deckId,
  suggestion,
  edits,
  onClose,
}: {
  deckId: number;
  suggestion: SuggestionOut;
  edits: ReturnType<typeof useSharedRuleEdits>;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [asked, setAsked] = useState(!suggestion.needs_name);
  const [preview, setPreview] = useState<PreviewOut | null>(null);
  const [keep, setKeep] = useState<Set<string>>(new Set());
  const [error, setError] = useState<unknown>(undefined);

  useEffect(() => {
    if (!asked) return;
    let live = true;
    previewOf(deckId, suggestion.key, suggestion.needs_name ? name : null).then(
      (found) => {
        if (!live) return;
        setPreview(found);
        setKeep(
          new Set(found.entries.filter((e) => e.default_keep).map((e) => planId(planRef(e.plan)))),
        );
      },
      (failed: unknown) => {
        if (!live) return;
        setError(failed);
        setAsked(!suggestion.needs_name);
      },
    );
    return () => {
      live = false;
    };
  }, [asked, deckId, suggestion.key, suggestion.needs_name, name]);

  function apply() {
    if (preview === null) return;
    const kept = preview.entries
      .filter((e) => keep.has(planId(planRef(e.plan))))
      .map((e) => e.plan);
    setError(undefined);
    edits.apply(preview.draft, kept).then(onClose, setError);
  }

  return (
    <Modal opened onClose={onClose} title={preview?.title ?? "Make it one rule"} size="xl">
      {!asked && (
        <Stack gap="xs">
          <Text size="sm">These heroes share no group. Name one to tag them together.</Text>
          <TextInput
            label="Group name"
            value={name}
            onChange={(event) => setName(event.currentTarget.value)}
          />
          <Group justify="flex-end">
            <Button disabled={name.trim() === ""} onClick={() => setAsked(true)}>
              Preview
            </Button>
          </Group>
        </Stack>
      )}
      {asked && preview === null && error === undefined && <Loader size="sm" />}
      {preview !== null && (
        <Stack gap="xs">
          <Text size="sm" c="dimmed">
            {preview.caption}
          </Text>
          {preview.entries.map((entry) => {
            const id = planId(planRef(entry.plan));
            return (
              <Entry
                key={id}
                entry={entry}
                keep={keep.has(id)}
                onChange={(on) => {
                  const next = new Set(keep);
                  if (on) next.add(id);
                  else next.delete(id);
                  setKeep(next);
                }}
              />
            );
          })}
          {preview.blocked !== "" && (
            <Text size="xs" c="dimmed">
              {preview.blocked}
            </Text>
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
        <Button disabled={preview === null || edits.pending} onClick={apply}>
          Apply
        </Button>
      </Group>
    </Modal>
  );
}
