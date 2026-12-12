import { Alert, Button, Group, Modal, Select, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import { targetOptionsOptions } from "../client/@tanstack/react-query.gen";
import type { MatchupOut } from "../client/types.gen";
import { usePlanActions } from "./usePlanActions";

/**
 * "New class/tag matchup": a class, talent or opponent tag that has no matchup yet, and the
 * heroes it covers. It starts as the plain plan; more plans are added on its page.
 */
export function TargetDialog({
  deckId,
  onClose,
  onCreated,
}: {
  deckId: number;
  onClose: () => void;
  onCreated: (page: MatchupOut) => void;
}) {
  const options = useQuery({
    ...targetOptionsOptions({ path: { deck_id: deckId } }),
    gcTime: 0,
  });
  const actions = usePlanActions(deckId);
  const [picked, setPicked] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const found = options.data?.find((option) => option.name === picked);
  function create() {
    if (picked === null) return;
    setError(undefined);
    actions.createTarget(picked).then(onCreated, setError);
  }
  return (
    <Modal opened onClose={onClose} title="New class/tag matchup">
      {options.error !== null && options.data === undefined && (
        <Alert color="red" role="alert">
          {errorMessage(options.error)}
        </Alert>
      )}
      <Select
        label="Class, talent or opponent tag"
        placeholder="Choose one"
        searchable
        data={(options.data ?? []).map((option) => ({ value: option.name, label: option.label }))}
        value={picked}
        onChange={setPicked}
        data-autofocus
      />
      {found !== undefined && (
        <Text size="sm" c="dimmed" mt="xs">
          {found.covers}
        </Text>
      )}
      <Text size="xs" c="dimmed" mt="xs">
        A target that already has a matchup is not offered; add plans on its page.
      </Text>
      {error !== undefined && (
        <Alert color="red" role="alert" mt="sm">
          {errorMessage(error)}
        </Alert>
      )}
      <Group justify="flex-end" mt="md">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button onClick={create} disabled={picked === null} loading={actions.busy}>
          Create
        </Button>
      </Group>
    </Modal>
  );
}
