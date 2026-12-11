import { Alert, Text } from "@mantine/core";
import { useLocation, useNavigate } from "@tanstack/react-router";
import type { ImportedOut } from "../client/types.gen";
import { LinkButton } from "../frame/links";

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}

function matchupText(done: ImportedOut) {
  if (done.matchups === "imported") {
    if (done.matchups_created === 0) return "Deck imported. No matchups were imported.";
    return `Imported ${plural(done.matchups_created, "matchup", "matchups")}. Ready to export.`;
  }
  if (done.matchups === "waiting") {
    return "Deck imported. Its matchups are not imported yet; the Deck tab says what is needed.";
  }
  return "Deck imported. Without a registration PDF there are no matchups yet.";
}

/** What the import did, on the matchups page the deck opens on; dismissible. */
export function ImportBanner({ deckId }: { deckId: number }) {
  const imported = useLocation({ select: (location) => location.state.imported });
  const navigate = useNavigate();
  if (imported === undefined || imported.deck_id !== deckId) return null;

  const canExport = imported.matchups === "imported" && imported.matchups_created > 0;
  return (
    <Alert
      color="teal"
      mb="md"
      title={matchupText(imported)}
      withCloseButton
      onClose={() => void navigate({ to: ".", replace: true, state: {} })}
      closeButtonLabel="Dismiss"
    >
      {canExport && (
        <LinkButton
          to="/decks/$deckId/print"
          params={{ deckId: String(deckId) }}
          search={{ download: true }}
          size="xs"
          mb="xs"
        >
          Download PDF
        </LinkButton>
      )}
      {imported.unclear_names > 0 && (
        <Text size="sm">
          {plural(imported.unclear_names, "matchup doesn't", "matchups don't")} name a hero yet:
          they print under their Fabrary name.
        </Text>
      )}
      {imported.unsided_cards > 0 && (
        <Text size="sm">
          {plural(imported.unsided_cards, "card is", "cards are")} never sided in
          {imported.unsided_copies === null
            ? ""
            : `, ${plural(imported.unsided_copies, "copy", "copies")} too many`}
          : the Deck tab lists them.
        </Text>
      )}
      {imported.warnings.length > 0 && (
        <details>
          <summary>Import notes</summary>
          <ul>
            {imported.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </details>
      )}
    </Alert>
  );
}
