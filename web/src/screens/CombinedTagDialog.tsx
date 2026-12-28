import {
  Alert,
  Button,
  CloseButton,
  Group,
  Modal,
  SegmentedControl,
  Select,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import { addCombinedTag, deleteCombinedTag, editCombinedTag } from "../client/sdk.gen";
import type {
  CombinedTagOut,
  FormulaOptionOut,
  TagFormulaInput as TagFormula,
  TagsOut,
} from "../client/types.gen";
import { invalidateDeck } from "../deckQueries";
import classes from "./Deck.module.css";
import { FormulaText, tagLabels } from "./FormulaText";

/** The API refuses more tags in one group, and a longer name. */
const MAX_PARTS = 20;
const MAX_NAME = 100;

const KINDS = [
  { kind: "role", group: "Your tags" },
  { kind: "combined", group: "Combined tags" },
  { kind: "inferred", group: "Automatic" },
];

type Part = TagFormula["parts"][number];

/** The tags to pick from by kind, without those in `used`. */
function picks(options: FormulaOptionOut[], used: Part[]) {
  return KINDS.map(({ kind, group }) => ({
    group,
    items: options
      .filter((o) => o.kind === kind && !used.includes(o.tag))
      .map((o) => ({ value: o.tag, label: o.label })),
  })).filter(({ items }) => items.length > 0);
}

/** The field that adds a tag; empty again after each one, so the next can be typed at once. */
function AddTag({
  label,
  data,
  onAdd,
}: {
  label: string;
  data: ReturnType<typeof picks>;
  onAdd: (tag: string) => void;
}) {
  // Mantine keeps the typed text while the value stays `null`.
  const [search, setSearch] = useState("");
  return (
    <Select
      aria-label={label}
      placeholder="+ Tag"
      flex={1}
      searchable
      searchValue={search}
      onSearchChange={setSearch}
      data={data}
      value={null}
      onChange={(tag) => {
        if (tag === null) return;
        onAdd(tag);
        setSearch("");
      }}
    />
  );
}

/** The rows of a formula, or of one group in it (`inGroup`: it can't hold another one). */
function Parts({
  formula,
  options,
  inGroup = false,
  onChange,
}: {
  formula: TagFormula;
  options: FormulaOptionOut[];
  inGroup?: boolean;
  onChange: (next: TagFormula) => void;
}) {
  const { op, parts } = formula;
  const set = (next: Part[]) => onChange({ op, parts: next });
  const replace = (at: number, part: Part) => set(parts.map((old, n) => (n === at ? part : old)));
  let groups = 0;
  return (
    <Stack gap={6}>
      <Group gap={8}>
        {!inGroup && <Text size="sm">A card needs</Text>}
        <SegmentedControl
          aria-label={inGroup ? "How the group joins its tags" : "How the tags are joined"}
          size="xs"
          data={[
            { value: "all", label: "all of" },
            { value: "any", label: "any of" },
          ]}
          value={op}
          onChange={(value) => onChange({ op: value as TagFormula["op"], parts })}
        />
        <Text size="sm" c={inGroup ? "dimmed" : undefined}>
          {inGroup ? "this group" : "these:"}
        </Text>
      </Group>
      {parts.map((part, at) => {
        const remove = () => set(parts.filter((_, n) => n !== at));
        if (typeof part !== "string") {
          groups += 1;
          return (
            <Group key={`group ${groups}`} gap={8} wrap="nowrap">
              <div className={classes.formulaGroup}>
                <Parts
                  formula={part}
                  options={options}
                  inGroup
                  onChange={(next) => replace(at, next)}
                />
              </div>
              <CloseButton aria-label="Remove the group" onClick={remove} />
            </Group>
          );
        }
        const label = options.find((o) => o.tag === part)?.label ?? part;
        const others = parts.filter((other) => other !== part);
        return (
          <Group key={`tag ${part}`} gap={8} wrap="nowrap">
            <Select
              aria-label={`Tag ${label}`}
              flex={1}
              searchable
              allowDeselect={false}
              data={picks(options, others)}
              value={part}
              onChange={(tag) => tag !== null && replace(at, tag)}
            />
            <CloseButton aria-label={`Remove ${label}`} onClick={remove} />
          </Group>
        );
      })}
      {parts.length < MAX_PARTS && (
        <Group gap={8} wrap="nowrap">
          <AddTag
            label={inGroup ? "Add a tag to the group" : "Add a tag"}
            data={picks(options, parts)}
            onAdd={(tag) => set([...parts, tag])}
          />
          {!inGroup && (
            <Button
              variant="default"
              size="compact-sm"
              onClick={() => set([...parts, { op: op === "all" ? "any" : "all", parts: [] }])}
            >
              + Group
            </Button>
          )}
        </Group>
      )}
    </Stack>
  );
}

const isFilled = (formula: TagFormula): boolean =>
  formula.parts.length > 0 &&
  formula.parts.every((part) => typeof part === "string" || isFilled(part));

/** The API refuses a group that is listed twice. */
function hasTwins({ parts }: TagFormula): boolean {
  return new Set(parts.map((part) => JSON.stringify(part))).size < parts.length;
}

/** Make a combined tag, or change or delete `tag`. */
export function CombinedTagDialog({
  deckId,
  tags,
  tag,
  onClose,
}: {
  deckId: number;
  tags: TagsOut;
  tag: CombinedTagOut | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const [name, setName] = useState(tag?.name ?? "");
  const [formula, setFormula] = useState<TagFormula>(tag?.formula ?? { op: "all", parts: [] });
  const send = useMutation({
    mutationFn: async (call: () => Promise<unknown>) => {
      await call();
      // Its name and cards show in the statistics, the shared rules and the matchups too.
      await invalidateDeck(queryClient, deckId);
    },
  });
  // Given per call: skipped once this dialog is gone, so it never closes the next one.
  const submit = (call: () => Promise<unknown>) => send.mutate(call, { onSuccess: onClose });
  const twins = isFilled(formula) && hasTwins(formula);
  // A tag no card has any more can stay in this formula, but not join another one.
  const options = [
    ...tags.formula_options.filter((o) => o.tag !== tag?.name),
    ...(tag?.missing.filter((m) => !tags.formula_options.some((o) => o.tag === m.tag)) ?? []),
  ];
  const save = () =>
    submit(() =>
      tag === null
        ? addCombinedTag({ path, body: { name, formula }, throwOnError: true })
        : editCombinedTag({
            path,
            body: { name: tag.name, new_name: name, formula },
            throwOnError: true,
          }),
    );
  return (
    <Modal opened onClose={onClose} title={tag === null ? "New combined tag" : `Edit ${tag.name}`}>
      <Stack gap="sm">
        <TextInput
          label="Name"
          maxLength={MAX_NAME}
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
        />
        <Parts formula={formula} options={options} onChange={setFormula} />
        {twins && (
          <Text size="sm" c="var(--app-warn)">
            Two groups are the same: change or remove one.
          </Text>
        )}
        {isFilled(formula) && !twins && (
          <section aria-label="Formula" className={`${classes.formula} ${classes.readBack}`}>
            <FormulaText formula={formula} labels={tagLabels(tags)} />
          </section>
        )}
        {send.isError && (
          <Alert color="red" role="alert">
            {errorMessage(send.error)}
          </Alert>
        )}
        <Group justify="space-between">
          {tag !== null && (
            <Button
              variant="subtle"
              color="red"
              disabled={send.isPending}
              onClick={() =>
                submit(() =>
                  deleteCombinedTag({ path, query: { name: tag.name }, throwOnError: true }),
                )
              }
            >
              Delete
            </Button>
          )}
          <Group ml="auto">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button
              disabled={name.trim() === "" || !isFilled(formula) || twins || send.isPending}
              onClick={save}
            >
              Save
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}
