import { ActionIcon, Badge, Button, Group, Text, TextInput, Title } from "@mantine/core";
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

/** Tag edits save at once, one at a time: each waits for the tag list to be fetched again. */
interface TagEdit {
  run: (call: () => Promise<unknown>) => Promise<unknown>;
  busy: boolean;
}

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
  const queryClient = useQueryClient();
  const { data: tags } = useQuery(deckTagsOptions({ path: { deck_id: deckId } }));
  const byCard = new Map(tags?.rows.map((row) => [idOf(row.key), row]));
  const mutation = useMutation({
    mutationFn: async (call: () => Promise<unknown>) => {
      await call();
      await queryClient.invalidateQueries({
        queryKey: deckTagsQueryKey({ path: { deck_id: deckId } }),
      });
    },
  });
  const tagEdit: TagEdit = { run: mutation.mutateAsync, busy: mutation.isPending };
  return (
    <div className={classes.cards}>
      <Title order={3} size="sm" className={classes.zoneTitle}>
        Cards<span>Main / sideboard</span>
      </Title>
      {mutation.isError && (
        <Text size="sm" c="red" role="alert" mb={6}>
          {errorMessage(mutation.error)}
        </Text>
      )}
      <ul className={classes.list} aria-label="Cards">
        {edit.rows.map((row) => (
          <CardRow
            key={idOf(row.key)}
            deckId={deckId}
            row={row}
            tags={byCard.get(idOf(row.key))}
            editing={editing}
            tagEdit={tagEdit}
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
  editing,
  tagEdit,
  locked,
}: {
  deckId: number;
  row: SplitRowOut;
  tags: CardTagRowOut | undefined;
  editing: ReturnType<typeof useDeckEdit>;
  tagEdit: TagEdit;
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
          <RoleTag
            key={tag}
            deckId={deckId}
            card={key}
            tag={tag}
            roles={tags.roles}
            tagEdit={tagEdit}
          />
        ))}
        {tags !== undefined && (
          <AddTag deckId={deckId} card={key} roles={tags.roles} tagEdit={tagEdit} />
        )}
      </span>
      {tags !== undefined && (
        <CoreLock deckId={deckId} card={key} locked={tags.core} tagEdit={tagEdit} />
      )}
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

function RoleTag({
  deckId,
  card,
  tag,
  roles,
  tagEdit,
}: {
  deckId: number;
  card: CardOut;
  tag: string;
  roles: string[];
  tagEdit: TagEdit;
}) {
  const remove = () =>
    tagEdit
      .run(() =>
        setCardTags({
          path: { deck_id: deckId },
          body: { name: card.name, pitch: card.pitch, tags: roles.filter((t) => t !== tag) },
          throwOnError: true,
        }),
      )
      .catch(() => undefined);
  return (
    <Badge
      size="sm"
      rightSection={
        <ActionIcon
          size="xs"
          variant="transparent"
          color="inherit"
          aria-label={`Remove tag ${tag} from ${card.name}`}
          disabled={tagEdit.busy}
          onClick={remove}
        >
          ×
        </ActionIcon>
      }
    >
      {tag}
    </Badge>
  );
}

function AddTag({
  deckId,
  card,
  roles,
  tagEdit,
}: {
  deckId: number;
  card: CardOut;
  roles: string[];
  tagEdit: TagEdit;
}) {
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState<unknown>(undefined);
  if (!adding) {
    return (
      <Button
        variant="subtle"
        size="compact-xs"
        aria-label={`Add tag to ${card.name}`}
        disabled={tagEdit.busy}
        onClick={() => setAdding(true)}
      >
        Add tag
      </Button>
    );
  }
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const tag = text.trim();
    if (tag === "") return;
    setError(undefined);
    try {
      await tagEdit.run(() =>
        setCardTags({
          path: { deck_id: deckId },
          body: { name: card.name, pitch: card.pitch, tags: [...roles, tag] },
          throwOnError: true,
        }),
      );
      setAdding(false);
      setText("");
    } catch (failure) {
      setError(failure);
    }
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
          error={error === undefined ? undefined : errorMessage(error)}
        />
        <Button size="compact-xs" type="submit" loading={tagEdit.busy}>
          Add
        </Button>
        <Button size="compact-xs" variant="default" onClick={() => setAdding(false)}>
          Cancel
        </Button>
      </Group>
    </form>
  );
}

function CoreLock({
  deckId,
  card,
  locked,
  tagEdit,
}: {
  deckId: number;
  card: CardOut;
  locked: boolean;
  tagEdit: TagEdit;
}) {
  const toggle = () =>
    tagEdit
      .run(() =>
        setCardCore({
          path: { deck_id: deckId },
          body: { name: card.name, pitch: card.pitch, locked: !locked },
          throwOnError: true,
        }),
      )
      .catch(() => undefined);
  return (
    <Button
      variant={locked ? "filled" : "default"}
      size="compact-xs"
      aria-label={`${locked ? "Unlock" : "Lock"} ${card.name} as core`}
      aria-pressed={locked}
      title="Core: this card is never swapped out"
      disabled={tagEdit.busy}
      onClick={toggle}
    >
      core
    </Button>
  );
}
