import { Alert, Button, Group, List, Modal, Text } from "@mantine/core";
import { useState } from "react";
import { errorMessage } from "../api";
import type { FlagViewOut, MatchupRowOut } from "../client/types.gen";
import { rowKey } from "./useAttentionFilter";
import { usePlanActions } from "./usePlanActions";

/** Names the matchups with this kind of warning and asks before acknowledging it in all. */
export function AcknowledgeAllDialog({
  deckId,
  flag,
  rows,
  onClose,
}: {
  deckId: number;
  flag: FlagViewOut;
  rows: MatchupRowOut[];
  onClose: () => void;
}) {
  const actions = usePlanActions(deckId);
  const [error, setError] = useState<unknown>(undefined);
  return (
    <Modal opened onClose={onClose} title={`Acknowledge "${flag.short}" in all matchups?`}>
      <Text size="sm" mb="xs">
        This warning is open in:
      </Text>
      <List size="sm">
        {rows.map((row) => (
          <List.Item key={rowKey(row.plan)}>{row.label}</List.Item>
        ))}
      </List>
      {error !== undefined && (
        <Alert color="red" role="alert" mt="sm">
          {errorMessage(error)}
        </Alert>
      )}
      <Group justify="flex-end" mt="md">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button
          loading={actions.busy}
          onClick={() => {
            setError(undefined);
            actions.acknowledgeEverywhere(flag.code).then(onClose, setError);
          }}
        >
          Acknowledge in {rows.length} {rows.length === 1 ? "matchup" : "matchups"}
        </Button>
      </Group>
    </Modal>
  );
}
