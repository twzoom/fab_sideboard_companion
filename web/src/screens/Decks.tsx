import { Badge, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { errorMessage, FORMAT_NAMES } from "../api";
import { decksOptions } from "../client/@tanstack/react-query.gen";
import type { DeckSummaryOut } from "../client/types.gen";
import { Banner, Face, heroStyle } from "../frame/Banner";
import frame from "../frame/Frame.module.css";
import { LinkButton } from "../frame/links";
import { DECK_TABS } from "../frame/tabs";
import classes from "./Decks.module.css";

const EMPTY =
  "No decks yet. Importing is not in the new app yet: import in the current app (just run), then reload.";

/** The saved decks. */
export function Decks() {
  const { data: decks, error } = useQuery(decksOptions());
  if (decks === undefined) {
    if (error === null) return null;
    return (
      <main className={frame.content} role="alert">
        {errorMessage(error)}
      </main>
    );
  }
  return (
    <>
      <Banner title="Decks" subtitle={decks.length === 1 ? "1 deck" : `${decks.length} decks`} />
      <div className={frame.row}>
        <Text size="sm" c="dimmed" className={frame.rowText}>
          {decks.length === 0 ? EMPTY : "Choose a deck."}
        </Text>
      </div>
      <main className={frame.content} data-scroll>
        {decks.map((deck) => (
          <DeckRow key={deck.deck_id} deck={deck} />
        ))}
      </main>
    </>
  );
}

function DeckRow({ deck }: { deck: DeckSummaryOut }) {
  const params = { deckId: String(deck.deck_id) };
  return (
    <div className={classes.deck} style={heroStyle(deck.hero)}>
      <Face hero={deck.hero} />
      <Link to="/decks/$deckId/matchups" params={params} className={classes.name}>
        <b>{deck.name}</b>
        <Text size="sm" c="dimmed">
          {deck.hero}, {FORMAT_NAMES[deck.format]}
        </Text>
      </Link>
      {deck.review_pending && <Badge color="amber">Update to review</Badge>}
      {DECK_TABS.map((tab) => (
        <LinkButton key={tab.to} to={tab.to} params={params} variant="default" size="xs">
          {tab.label}
        </LinkButton>
      ))}
    </div>
  );
}
