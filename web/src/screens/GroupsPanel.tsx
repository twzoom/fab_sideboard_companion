import {
  Alert,
  Button,
  CloseButton,
  Group,
  Modal,
  MultiSelect,
  Select,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { useState } from "react";
import { errorMessage } from "../api";
import type { GroupOut, SharedRulesOut } from "../client/types.gen";
import classes from "./SharedRules.module.css";
import type { useSharedRuleEdits } from "./useSharedRules";

type Edits = ReturnType<typeof useSharedRuleEdits>;

/** A name, and for a new group its heroes. */
function GroupDialog({
  title,
  start,
  heroes,
  onSubmit,
  onClose,
}: {
  title: string;
  start: string;
  /** The heroes to pick from; `null` asks for the name only. */
  heroes: string[] | null;
  onSubmit: (name: string, heroes: string[]) => Promise<unknown>;
  onClose: () => void;
}) {
  const [name, setName] = useState(start);
  const [picked, setPicked] = useState<string[]>([]);
  const [error, setError] = useState<unknown>(undefined);
  const ready = name.trim() !== "" && (heroes === null || picked.length > 0);
  return (
    <Modal opened onClose={onClose} title={title}>
      <Stack gap="sm">
        <TextInput
          label="Group name"
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
        />
        {heroes !== null && (
          <MultiSelect
            label="Heroes"
            searchable
            data={heroes}
            value={picked}
            onChange={setPicked}
          />
        )}
        {error !== undefined && (
          <Alert color="red" role="alert">
            {errorMessage(error)}
          </Alert>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={!ready}
            onClick={() => void onSubmit(name.trim(), picked).then(onClose, setError)}
          >
            Save
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function GroupCard({
  group,
  options,
  edits,
  onRename,
  onError,
}: {
  group: GroupOut;
  options: string[];
  edits: Edits;
  onRename: () => void;
  onError: (error: unknown) => void;
}) {
  const left = options.filter((hero) => !group.heroes.includes(hero));
  return (
    <div className={classes.group}>
      <Group justify="space-between">
        <b>{group.name}</b>
        <Button size="compact-xs" variant="subtle" color="gray" onClick={onRename}>
          Rename
        </Button>
      </Group>
      <Group gap={4} mt={4}>
        {group.heroes.map((hero) => (
          <Group key={hero} gap={2} wrap="nowrap">
            <Text size="xs">{hero}</Text>
            <CloseButton
              size="xs"
              aria-label={`Take ${hero} out of ${group.name}`}
              onClick={() =>
                void edits
                  .setGroupHeroes(
                    group.name,
                    group.heroes.filter((h) => h !== hero),
                  )
                  .catch(onError)
              }
            />
          </Group>
        ))}
      </Group>
      <Select
        mt={6}
        size="xs"
        searchable
        placeholder="+ Hero"
        aria-label={`Add a hero to ${group.name}`}
        data={left}
        value={null}
        onChange={(hero) =>
          hero !== null &&
          void edits.setGroupHeroes(group.name, [...group.heroes, hero]).catch(onError)
        }
      />
    </div>
  );
}

/** The opponent groups: the heroes of each, a new group, a new name. */
export function GroupsPanel({ page, edits }: { page: SharedRulesOut; edits: Edits }) {
  const [dialog, setDialog] = useState<"new" | string | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  return (
    <div>
      <Text fw={600} size="sm" mb={4}>
        Opponent groups
      </Text>
      <Text size="xs" c="dimmed" mb="sm">
        Shared rules can name a group; the heroes in it get those rules.
      </Text>
      {page.groups.map((group) => (
        <GroupCard
          key={group.name}
          group={group}
          options={page.group_hero_options}
          edits={edits}
          onRename={() => setDialog(group.name)}
          onError={setError}
        />
      ))}
      <Button size="compact-sm" variant="default" onClick={() => setDialog("new")}>
        New group
      </Button>
      <Text size="xs" c="dimmed" mt="xs">
        A group whose last hero leaves is gone. Changing a group changes the matchups its rules
        reach.
      </Text>
      {error !== undefined && (
        <Alert color="red" mt="xs" role="alert">
          {errorMessage(error)}
        </Alert>
      )}
      {dialog === "new" && (
        <GroupDialog
          title="New group"
          start=""
          heroes={page.group_hero_options}
          onSubmit={(name, heroes) => edits.addGroup(name, heroes)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog !== null && dialog !== "new" && (
        <GroupDialog
          title={`Rename ${dialog}`}
          start={dialog}
          heroes={null}
          onSubmit={(name) => edits.renameGroup(dialog, name)}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  );
}
