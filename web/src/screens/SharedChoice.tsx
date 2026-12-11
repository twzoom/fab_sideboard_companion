import { Button, Group, Modal, Text } from "@mantine/core";
import type { CardOut } from "../client/types.gen";
import { swapTitle } from "./ShareDialog";

/** The two answers to changing a swap that other matchups use too. */
export type Answer = "here" | "everywhere";

/**
 * A swap several matchups share is about to change: ask whether only this matchup changes or
 * every matchup that uses it. Going back to the default can only be done here.
 */
export function SharedChoice({
  card,
  heroes,
  change,
  onAnswer,
  onClose,
}: {
  card: CardOut;
  heroes: string[];
  change: number;
  onAnswer: (answer: Answer) => void;
  onClose: () => void;
}) {
  return (
    <Modal opened onClose={onClose} title={`Change ${card.name}?`}>
      <Text size="sm" mb="xs">
        {heroes.length > 0
          ? `This swap is shared with ${heroes.join(", ")}.`
          : "This swap is shared with other matchups."}
      </Text>
      <Text size="sm" c="dimmed" mb="md">
        {change === 0
          ? "Putting it back to the default can only be done here."
          : `${swapTitle(card, change)} here only, or in every matchup that uses it?`}
      </Text>
      <Group justify="flex-end">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button variant="default" data-autofocus onClick={() => onAnswer("here")}>
          Here only
        </Button>
        <Button disabled={change === 0} onClick={() => onAnswer("everywhere")}>
          Everywhere
        </Button>
      </Group>
    </Modal>
  );
}
