import { Button, Group, Stack, Text } from "@mantine/core";
import type { OfferOut, SuggestionOut } from "../client/types.gen";
import classes from "./SharedRules.module.css";
import { offersShown } from "./useDismissed";

/**
 * A suggestion in plain words, with the ways to look at it and to send it away. One of two ways:
 * to make one rule of the swaps, or to tag the heroes first; a dismissed one is left out. Shows
 * nothing when all are.
 */
export function SuggestionLine({
  suggestion,
  dismissed,
  onPreview,
  onDismiss,
  showHeroes = true,
}: {
  suggestion: SuggestionOut;
  dismissed: Set<string>;
  onPreview: (offer: OfferOut) => void;
  onDismiss: (keys: string[]) => void;
  showHeroes?: boolean;
}) {
  const offers = offersShown(suggestion, dismissed);
  const [first, second] = offers;
  if (first === undefined) return null;
  // With one way left, the sentence is that way's own.
  const text = second === undefined ? first.text : suggestion.text;
  return (
    <div className={classes.suggestion}>
      <Stack gap="xs">
        <Text size="sm">
          {text.map((span, index) =>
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
        <Group gap="xs">
          {second === undefined ? (
            <Button size="compact-sm" onClick={() => onPreview(first)}>
              Preview
            </Button>
          ) : (
            offers.map((offer) => (
              <Button
                key={offer.key}
                size="compact-sm"
                variant={offer.needs_name ? "default" : "filled"}
                onClick={() => onPreview(offer)}
              >
                {offer.needs_name ? "Preview with a new tag" : "Preview as one rule"}
              </Button>
            ))
          )}
          <Button
            size="compact-sm"
            variant="subtle"
            color="gray"
            onClick={() => onDismiss(offers.map((offer) => offer.dismiss_key))}
          >
            Dismiss
          </Button>
        </Group>
      </Stack>
      {showHeroes && (
        <Text size="xs" c="dimmed" mt={2}>
          {suggestion.heroes}
        </Text>
      )}
    </div>
  );
}
