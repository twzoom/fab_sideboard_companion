import { useParams } from "@tanstack/react-router";
import { ComingSoon } from "./ComingSoon";
import { ImportBanner } from "./ImportBanner";

/** The matchups tab: not built yet; after an import it shows the import's banner. */
export function Matchups() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  return (
    <>
      <ImportBanner deckId={Number(deckId)} />
      <ComingSoon what="Matchups" />
    </>
  );
}
