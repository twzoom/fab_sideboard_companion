import { Button, Group, Modal, Text } from "@mantine/core";

/** Save, Discard or Stay: shown before unsaved deck changes are dropped. */
export function LeaveDialog({
  busy,
  onSave,
  onDiscard,
  onStay,
}: {
  busy: boolean;
  onSave: () => void;
  onDiscard: () => void;
  onStay: () => void;
}) {
  return (
    <Modal opened onClose={onStay} title="Unsaved changes">
      <Text mb="md">Your card and equipment changes are not saved.</Text>
      <Group justify="flex-end">
        <Button variant="subtle" onClick={onStay}>
          Stay
        </Button>
        <Button variant="default" onClick={onDiscard} disabled={busy}>
          Discard
        </Button>
        <Button onClick={onSave} disabled={busy}>
          Save
        </Button>
      </Group>
    </Modal>
  );
}
