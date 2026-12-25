import { useParams } from "@tanstack/react-router";
import { MatchupGrid } from "./MatchupGrid";
import classes from "./Matchups.module.css";
import { ViewToggle } from "./ViewToggle";

/** The matchups tab's second view: every plan against every card. */
export function MatchupsAll() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  const id = Number(deckId);
  return (
    <div className={classes.screen}>
      <div className={classes.viewToggle}>
        <ViewToggle deckId={id} value="all" />
      </div>
      {/* Another deck is another grid: its rows and unsaved edits are its own. */}
      <MatchupGrid key={id} deckId={id} />
    </div>
  );
}
