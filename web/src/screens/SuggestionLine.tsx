import { Button, Group, Text } from "@mantine/core";
import type { SuggestionOut } from "../client/types.gen";
import classes from "./SharedRules.module.css";

/** A suggestion in plain words, with the way to look at it and to send it away. */
export function SuggestionLine({
  suggestion,
  onPreview,
  onDismiss,
  showHeroes = true,
}: {
  suggestion: SuggestionOut;
  onPreview: () => void;
  onDismiss: () => void;
  showHeroes?: boolean;
}) {
  return (
    <div className={classes.suggestion}>
      <Group wrap="nowrap" gap="sm" align="flex-start">
        <Text size="sm" style={{ flex: 1 }}>
          {suggestion.text.map((span, index) =>
            span.strong ? (
              // The pieces of a sentence never reorder.
              // biome-ignore lint/suspicious/noArrayIndexKey: fixed order
              <b key={index}>{span.text}</b>
            ) : (
              // biome-ignore lint/suspicious/noArrayIndexKey: fixed order
              <span key={index}>{span.text}</span>
            ),
          )}
        </Text>
        <Button size="compact-sm" onClick={onPreview}>
          Preview
        </Button>
        <Button size="compact-sm" variant="subtle" color="gray" onClick={onDismiss}>
          Dismiss
        </Button>
      </Group>
      {showHeroes && (
        <Text size="xs" c="dimmed" mt={2}>
          {suggestion.heroes}
        </Text>
      )}
    </div>
  );
}
