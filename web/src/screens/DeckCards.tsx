import { ActionIcon, Badge, Button, Group, TextInput, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { errorMessage } from "../api";
import { deckTagsOptions, deckTagsQueryKey } from "../client/@tanstack/react-query.gen";
import { setCardCore, setCardTags } from "../client/sdk.gen";
import type { CardOut, CardTagRowOut, EditOut, SplitRowOut } from "../client/types.gen";
import { PITCH_COLORS } from "../frame/PitchBar";
import classes from "./Deck.module.css";
import type { useDeckEdit } from "./useDeckEdit";

const idOf = (card: CardOut) => `${card.name}|${card.pitch}`;

/** One list of the deck's cards: counts, buttons that move a copy, tags and the core lock. */
export function DeckCards({
  deckId,
  edit,
  editing,
}: {
  deckId: number;
  edit: EditOut;
  editing: ReturnType<typeof useDeckEdit>;
}) {
  const { data: tags } = useQuery(deckTagsOptions({ path: { deck_id: deckId } }));
  const byCard = new Map(tags?.rows.map((row) => [idOf(row.key), row]));
  const labels = new Map(tags?.options.map((option) => [option.tag, option.label]));
  return (
    <div className={classes.cards}>
      <Title order={3} size="sm" className={classes.zoneTitle}>
        Cards<span>Main / sideboard</span>
      </Title>
      <ul className={classes.list} aria-label="Cards">
        {edit.rows.map((row) => (
          <CardRow
            key={idOf(row.key)}
            deckId={deckId}
            row={row}
            tags={byCard.get(idOf(row.key))}
            labels={labels}
            editing={editing}
            locked={edit.locked}
          />
        ))}
      </ul>
    </div>
  );
}

function CardRow({
  deckId,
  row,
  tags,
  labels,
  editing,
  locked,
}: {
  deckId: number;
  row: SplitRowOut;
  tags: CardTagRowOut | undefined;
  labels: Map<string, string>;
  editing: ReturnType<typeof useDeckEdit>;
  locked: boolean;
}) {
  const { key } = row;
  return (
    <li className={classes.row} data-moved={row.differs || undefined}>
      <i
        className={classes.pitch}
        style={{ background: PITCH_COLORS[key.pitch]?.color }}
        aria-hidden
      />
      <span className={classes.name} title={key.name}>
        {key.name}
      </span>
      <span className={classes.tags}>
        {tags?.roles.map((tag) => (
          <RoleTag key={tag} deckId={deckId} card={key} tag={tag} roles={tags.roles} />
        ))}
        {tags?.inferred.map((tag) => (
          <Badge key={tag} variant="outline" color="gray" size="sm">
            {labels.get(tag) ?? tag}
          </Badge>
        ))}
        {tags !== undefined && <AddTag deckId={deckId} card={key} roles={tags.roles} />}
      </span>
      {tags !== undefined && <CoreLock deckId={deckId} card={key} locked={tags.core} />}
      <ActionIcon
        variant="default"
        size="sm"
        aria-label={`Move ${key.name} to sideboard`}
        disabled={row.main === 0 || locked}
        onClick={() => editing.move(key, true)}
      >
        −
      </ActionIcon>
      <span className={classes.counts}>
        {row.main} / {row.side}
      </span>
      <ActionIcon
        variant="default"
        size="sm"
        aria-label={`Move ${key.name} to main deck`}
        disabled={row.side === 0 || locked}
        onClick={() => editing.move(key, false)}
      >
        +
      </ActionIcon>
      {row.differs && (
        <Button
          variant="subtle"
          size="compact-xs"
          aria-label={`Reset ${key.name}`}
          onClick={() => editing.reset(key)}
        >
          Reset
        </Button>
      )}
    </li>
  );
}

/** Tags save at once: the tag list refetches after each one. */
function useTagEdit(deckId: number) {
  const queryClient = useQueryClient();
  return {
    queryClient,
    refetch: () =>
      queryClient.invalidateQueries({ queryKey: deckTagsQueryKey({ path: { deck_id: deckId } }) }),
  };
}

function RoleTag({
  deckId,
  card,
  tag,
  roles,
}: {
  deckId: number;
  card: CardOut;
  tag: string;
  roles: string[];
}) {
  const { refetch } = useTagEdit(deckId);
  const remove = useMutation({
    mutationFn: () =>
      setCardTags({
        path: { deck_id: deckId },
        body: { name: card.name, pitch: card.pitch, tags: roles.filter((t) => t !== tag) },
        throwOnError: true,
      }),
    onSuccess: refetch,
  });
  return (
    <Badge
      size="sm"
      rightSection={
        <ActionIcon
          size="xs"
          variant="transparent"
          color="inherit"
          aria-label={`Remove tag ${tag} from ${card.name}`}
          onClick={() => remove.mutate()}
        >
          ×
        </ActionIcon>
      }
    >
      {tag}
    </Badge>
  );
}

function AddTag({ deckId, card, roles }: { deckId: number; card: CardOut; roles: string[] }) {
  const { refetch } = useTagEdit(deckId);
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const add = useMutation({
    mutationFn: (tag: string) =>
      setCardTags({
        path: { deck_id: deckId },
        body: { name: card.name, pitch: card.pitch, tags: [...roles, tag] },
        throwOnError: true,
      }),
    onSuccess: () => {
      setAdding(false);
      setText("");
      return refetch();
    },
  });
  if (!adding) {
    return (
      <Button
        variant="subtle"
        size="compact-xs"
        aria-label={`Add tag to ${card.name}`}
        onClick={() => setAdding(true)}
      >
        Add tag
      </Button>
    );
  }
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (text.trim() !== "") add.mutate(text.trim());
  };
  return (
    <form onSubmit={submit}>
      <Group gap={4} wrap="nowrap">
        <TextInput
          size="xs"
          autoFocus
          aria-label={`New tag for ${card.name}`}
          value={text}
          onChange={(event) => setText(event.currentTarget.value)}
          error={add.isError ? errorMessage(add.error) : undefined}
        />
        <Button size="compact-xs" type="submit" loading={add.isPending}>
          Add
        </Button>
        <Button size="compact-xs" variant="default" onClick={() => setAdding(false)}>
          Cancel
        </Button>
      </Group>
    </form>
  );
}

function CoreLock({ deckId, card, locked }: { deckId: number; card: CardOut; locked: boolean }) {
  const { refetch } = useTagEdit(deckId);
  const toggle = useMutation({
    mutationFn: () =>
      setCardCore({
        path: { deck_id: deckId },
        body: { name: card.name, pitch: card.pitch, locked: !locked },
        throwOnError: true,
      }),
    onSuccess: refetch,
  });
  return (
    <Button
      variant={locked ? "filled" : "default"}
      size="compact-xs"
      aria-label={`${locked ? "Unlock" : "Lock"} ${card.name} as core`}
      aria-pressed={locked}
      title="Core: this card is never swapped out"
      onClick={() => toggle.mutate()}
    >
      core
    </Button>
  );
}
