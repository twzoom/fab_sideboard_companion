import { Alert, Text } from "@mantine/core";
import { useLocation, useNavigate } from "@tanstack/react-router";

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}

/** What an update (or a finished review) did, on the matchups page the deck opens on. */
export function UpdateBanner({ deckId }: { deckId: number }) {
  const updated = useLocation({ select: (location) => location.state.updated });
  const navigate = useNavigate();
  if (updated === undefined || updated.deck_id !== deckId) return null;

  return (
    <Alert
      color="teal"
      mb="md"
      title={
        updated.version_added
          ? "Deck updated."
          : "No changes: the deck is as it was, no new version was added."
      }
      withCloseButton
      onClose={() => void navigate({ to: ".", replace: true, state: {} })}
      closeButtonLabel="Dismiss"
    >
      {updated.version_added && !updated.pending && (
        <Text size="sm">No matchup needed a review.</Text>
      )}
      {updated.matchups_created > 0 && (
        <Text size="sm">
          {plural(updated.matchups_created, "Fabrary matchup", "Fabrary matchups")} imported.
        </Text>
      )}
      {updated.matchups_waiting && (
        <Text size="sm">Its Fabrary matchups are imported once the default loadout is picked.</Text>
      )}
      {updated.warnings.length > 0 && (
        <details>
          <summary>Import notes</summary>
          <ul>
            {updated.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </details>
      )}
    </Alert>
  );
}
