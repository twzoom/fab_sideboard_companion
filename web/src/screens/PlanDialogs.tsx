import {
  Alert,
  Button,
  Checkbox,
  Group,
  Modal,
  Radio,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import { deleteDialogOptions, variantOptionsOptions } from "../client/@tanstack/react-query.gen";
import type { MatchupOut, PlanKind } from "../client/types.gen";
import { usePlanActions } from "./usePlanActions";
import type { PlanRef } from "./usePlanEdits";

/** The longest name of a custom plan (`MAX_VARIANT_NAME_LENGTH` of the library). */
const MAX_NAME = 40;

const KIND_TITLES: Record<PlanKind, string> = {
  plain: "Matchup (plain)",
  first: "Going first",
  second: "Going second",
  custom: "Custom",
};

function Failure({ error }: { error: unknown }) {
  return error === undefined ? null : (
    <Alert color="red" role="alert" mt="sm">
      {errorMessage(error)}
    </Alert>
  );
}

/**
 * "New plan": the kind, a name for a custom plan and which of the opponent's rules it uses
 * (shared with the other plans, never copied). A hero without a plan has no rules to offer.
 */
export function NewPlanDialog({
  deckId,
  hero,
  onClose,
  onCreated,
}: {
  deckId: number;
  hero: string;
  onClose: () => void;
  onCreated: (page: MatchupOut) => void;
}) {
  const options = useQuery(variantOptionsOptions({ path: { deck_id: deckId }, query: { hero } }));
  const actions = usePlanActions(deckId);
  const [kind, setKind] = useState<PlanKind | null>(null);
  const [name, setName] = useState("");
  const [off, setOff] = useState<Set<string>>(new Set());
  const [error, setError] = useState<unknown>(undefined);
  const data = options.data;
  const chosen = kind ?? data?.kinds[0] ?? "custom";

  function create() {
    if (data === undefined) return;
    const plan: PlanRef = { hero, kind: chosen, name: chosen === "custom" ? name.trim() : "" };
    const rules = data.rules.filter((rule) => !off.has(rule.id)).map((rule) => rule.id);
    setError(undefined);
    actions.createVariant({ plan, rules }).then(onCreated, setError);
  }

  return (
    <Modal opened onClose={onClose} title={`New plan against ${data?.label ?? hero}`}>
      {options.error !== null && data === undefined && (
        <Alert color="red" role="alert">
          {errorMessage(options.error)}
        </Alert>
      )}
      {data !== undefined && (
        <Stack gap="sm">
          <Radio.Group label="Plan" value={chosen} onChange={(value) => setKind(value as PlanKind)}>
            <Stack gap={4} mt={4}>
              {data.kinds.map((each) => (
                <Radio key={each} value={each} label={KIND_TITLES[each]} />
              ))}
            </Stack>
          </Radio.Group>
          {chosen === "custom" && (
            <TextInput
              label="Plan name"
              placeholder="e.g. Fatigue build, a player's name"
              maxLength={MAX_NAME}
              value={name}
              onChange={(event) => setName(event.currentTarget.value)}
              data-autofocus
            />
          )}
          {data.rules.length > 0 && (
            <Stack gap={4}>
              <Text fw={600} size="sm">
                Use these rules?
              </Text>
              {data.rules.map((rule) => (
                <Checkbox
                  key={rule.id}
                  label={rule.title}
                  checked={!off.has(rule.id)}
                  onChange={(event) => {
                    const next = new Set(off);
                    if (event.currentTarget.checked) next.delete(rule.id);
                    else next.add(rule.id);
                    setOff(next);
                  }}
                />
              ))}
              <Text size="xs" c="dimmed">
                Ticked rules are shared, not copied. You can change this later on the plan's page.
                General rules apply as usual.
              </Text>
            </Stack>
          )}
        </Stack>
      )}
      <Failure error={error} />
      <Group justify="flex-end" mt="md">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button
          onClick={create}
          disabled={data === undefined || (chosen === "custom" && name.trim() === "")}
          loading={actions.busy}
        >
          Create
        </Button>
      </Group>
    </Modal>
  );
}

/** "Rename": the custom plan's new name. */
export function RenameDialog({
  deckId,
  plan,
  onClose,
  onRenamed,
}: {
  deckId: number;
  plan: PlanRef;
  onClose: () => void;
  onRenamed: (page: MatchupOut) => void;
}) {
  const actions = usePlanActions(deckId);
  const [name, setName] = useState(plan.name);
  const [error, setError] = useState<unknown>(undefined);
  function rename() {
    setError(undefined);
    actions.renameVariant({ plan, name: name.trim() }).then(onRenamed, setError);
  }
  return (
    <Modal opened onClose={onClose} title={`Rename ${plan.name}`}>
      <TextInput
        label="Plan name"
        description={`At most ${MAX_NAME} characters, unique for this hero.`}
        maxLength={MAX_NAME}
        value={name}
        onChange={(event) => setName(event.currentTarget.value)}
        data-autofocus
      />
      <Failure error={error} />
      <Group justify="flex-end" mt="md">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button
          onClick={rename}
          disabled={name.trim() === "" || name.trim() === plan.name}
          loading={actions.busy}
        >
          Rename
        </Button>
      </Group>
    </Modal>
  );
}

/** "Delete": says first what goes with the plan (the server words it), then deletes it. */
export function DeleteDialog({
  deckId,
  plan,
  onClose,
  onDeleted,
}: {
  deckId: number;
  plan: PlanRef;
  onClose: () => void;
  onDeleted: (plan: PlanRef) => void;
}) {
  const dialog = useQuery({
    ...deleteDialogOptions({ path: { deck_id: deckId }, query: plan }),
    gcTime: 0,
  });
  const actions = usePlanActions(deckId);
  const [error, setError] = useState<unknown>(undefined);
  const data = dialog.data;
  function remove() {
    setError(undefined);
    actions.deleteMatchup(plan).then(() => onDeleted(plan), setError);
  }
  return (
    <Modal opened onClose={onClose} title={data?.title ?? "Delete"}>
      {dialog.error !== null && data === undefined && (
        <Alert color="red" role="alert">
          {errorMessage(dialog.error)}
        </Alert>
      )}
      {data !== undefined && <Text>{data.text}</Text>}
      <Failure error={error} />
      <Group justify="flex-end" mt="md">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button color="red" onClick={remove} disabled={data === undefined} loading={actions.busy}>
          {data?.confirm ?? "Delete"}
        </Button>
      </Group>
    </Modal>
  );
}
