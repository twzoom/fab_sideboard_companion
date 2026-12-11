import {
  Alert,
  Button,
  Group,
  Modal,
  MultiSelect,
  NumberInput,
  Stack,
  Switch,
  Text,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import { sharedRuleReach } from "../client/sdk.gen";
import type { SharedRuleOut, SharedRulesOut } from "../client/types.gen";
import type { useSharedRuleEdits } from "./useSharedRules";

/**
 * Edit a shared rule: whom it applies to, how many each line moves, and the matchups it is on
 * in. Cards and tag lines are not changed here. The on/off switches act at once.
 */
export function RuleEditDialog({
  deckId,
  rule,
  page,
  edits,
  onClose,
}: {
  deckId: number;
  rule: SharedRuleOut;
  page: SharedRulesOut;
  edits: ReturnType<typeof useSharedRuleEdits>;
  onClose: () => void;
}) {
  const [heroes, setHeroes] = useState(rule.heroes);
  const [tags, setTags] = useState(rule.opponent_tags);
  const [classes, setClasses] = useState(rule.classes_talents);
  const [counts, setCounts] = useState<Record<number, number>>({});
  const [error, setError] = useState<unknown>(undefined);

  const who = { heroes, opponent_tags: tags, classes_talents: classes };
  const reach = useQuery({
    queryKey: ["rule-reach", deckId, who],
    queryFn: () =>
      sharedRuleReach({ path: { deck_id: deckId }, body: who, throwOnError: true }).then(
        (answer) => answer.data.heroes.length,
      ),
  });
  const heroOptions = page.hero_options.map((o) => ({ value: o.name, label: o.label }));
  // A rule keeps naming a group or class that is gone, so it stays on the list.
  const groupNames = [...new Set([...page.groups.map((g) => g.name), ...rule.opponent_tags])];
  const becomesPlain = rule.is_swap && (tags.length > 0 || classes.length > 0);
  const empty = heroes.length + tags.length + classes.length === 0;

  function save() {
    setError(undefined);
    const changed = Object.entries(counts).map(([index, count]) => ({
      index: Number(index),
      count,
    }));
    edits.edit(rule.rule_id, { ...who, counts: changed }).then(onClose, setError);
  }

  return (
    <Modal opened onClose={onClose} title="Edit shared rule" size="lg">
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {rule.title}
        </Text>
        {rule.lines.map((line) => (
          <Group key={line.index} justify="space-between">
            <Text size="sm">{line.text}</Text>
            {line.editable ? (
              <NumberInput
                aria-label={`Count of ${line.text}`}
                w={80}
                min={1}
                max={9}
                allowDecimal={false}
                value={counts[line.index] ?? line.count}
                onChange={(value) => {
                  if (typeof value === "number") setCounts({ ...counts, [line.index]: value });
                }}
              />
            ) : (
              <Text size="xs" c="dimmed">
                a pair of equipment: change it on the matchup
              </Text>
            )}
          </Group>
        ))}
        <MultiSelect
          label="Heroes and matchups"
          searchable
          data={heroOptions}
          value={heroes}
          onChange={setHeroes}
        />
        <Group grow align="flex-start">
          <MultiSelect
            label="Groups"
            searchable
            data={groupNames}
            value={tags}
            onChange={setTags}
          />
          <MultiSelect
            label="Classes and talents"
            searchable
            data={page.class_options}
            value={classes}
            onChange={setClasses}
          />
        </Group>
        <Text size="xs" c="dimmed" aria-live="polite">
          {reach.data === undefined
            ? ""
            : `Reaches ${reach.data} ${reach.data === 1 ? "hero" : "heroes"}.`}
        </Text>
        {becomesPlain && (
          <Alert color="yellow">
            With a group or class this is no longer a shared swap: suggestions and the grid stop
            reading it.
          </Alert>
        )}
        <div>
          <Text size="sm" fw={500} mb={4}>
            On in
          </Text>
          {rule.reach.length === 0 && (
            <Text size="sm" c="dimmed">
              No matchup yet.
            </Text>
          )}
          <Group gap="md">
            {rule.reach.map((entry) => (
              <Switch
                key={`${entry.plan.hero}|${entry.plan.kind}|${entry.plan.name}`}
                label={entry.label}
                checked={entry.on}
                disabled={edits.pending}
                onChange={(event) =>
                  void edits
                    .setOn(rule.rule_id, entry.plan, event.currentTarget.checked)
                    .catch(setError)
                }
              />
            ))}
          </Group>
        </div>
        {error !== undefined && (
          <Alert color="red" role="alert">
            {errorMessage(error)}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={empty || edits.pending} onClick={save}>
            Save
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
