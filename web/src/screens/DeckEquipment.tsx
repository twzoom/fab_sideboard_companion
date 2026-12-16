import { Button, Group, Text, Title } from "@mantine/core";
import type { EditOut, ItemChipOut } from "../client/types.gen";
import { Icon } from "../frame/Icon";
import classes from "./Deck.module.css";
import type { useDeckEdit } from "./useDeckEdit";

function chipLabel(chip: ItemChipOut): string {
  let text = chip.key.name;
  if (chip.note !== "") text += ` (${chip.note})`;
  if (chip.left > 0) text += ` · ${chip.left} left`;
  return text;
}

/** The default loadout: one button per item in each slot it can go in. */
export function DeckEquipment({
  edit,
  editing,
}: {
  edit: EditOut;
  editing: ReturnType<typeof useDeckEdit>;
}) {
  return (
    <section aria-label="Equipment">
      <Title order={3} size="sm" className={classes.zoneTitle}>
        Equipment
      </Title>
      {edit.equipment.rows.map((row) => (
        <div key={row.group} className={classes.slot} data-open={row.pending || undefined}>
          <Text size="sm" c="dimmed">
            {row.group}
          </Text>
          <Group gap={6}>
            {row.chips.map((chip) => (
              <Button
                key={`${chip.key.name}|${chip.key.pitch}|${chip.number}`}
                size="compact-sm"
                variant={chip.worn ? "filled" : "default"}
                aria-pressed={chip.worn}
                disabled={edit.locked || (chip.reason !== "" && !chip.worn)}
                title={chip.reason === "" ? undefined : chip.reason}
                leftSection={chip.icon === "" ? undefined : <Icon name={chip.icon} size={14} />}
                onClick={() => editing.toggle(row.group, chip)}
              >
                {chipLabel(chip)}
              </Button>
            ))}
            {row.chips.length === 0 && (
              <Text size="xs" c="dimmed">
                nothing in the deck
              </Text>
            )}
            {row.leave_empty !== "" && !edit.locked && (
              <Button
                size="compact-sm"
                variant="subtle"
                onClick={() => editing.leaveEmpty(row.leave_empty)}
              >
                Leave empty
              </Button>
            )}
            {row.left_empty && (
              <Text size="xs" c="dimmed">
                left empty
              </Text>
            )}
          </Group>
        </div>
      ))}
      {/* Below the rows: it goes with a pick and must not move the buttons. */}
      {edit.equipment.open_titles.length > 0 && (
        <Text size="sm" c="yellow" mb={6}>
          Wear one of each group's items, or leave it empty: {edit.equipment.open_titles.join(", ")}
          .
        </Text>
      )}
    </section>
  );
}
