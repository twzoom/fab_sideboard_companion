import { Alert, Button, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useParams } from "@tanstack/react-router";
import { errorMessage, FORMAT_NAMES } from "../api";
import { deckOptions } from "../client/@tanstack/react-query.gen";
import { NotFound } from "../screens/NotFound";
import { Banner } from "./Banner";
import classes from "./Frame.module.css";
import { LinkButton } from "./links";
import { PitchBar } from "./PitchBar";
import { useScrollMemory } from "./scrollMemory";
import { DECK_TABS, useDeckTab } from "./tabs";

/** A deck's pages: its banner, its tabs and the open tab. */
export function DeckFrame() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  // Fifteen digits stay exact in JavaScript and below the API's largest id.
  if (!/^[1-9]\d{0,14}$/.test(deckId)) return <NotFound />;
  return <OpenDeck deckId={deckId} />;
}

function OpenDeck({ deckId }: { deckId: string }) {
  const { data: deck, error } = useQuery(deckOptions({ path: { deck_id: Number(deckId) } }));
  const tab = useDeckTab();
  const scroll = useScrollMemory(`${deckId}|${tab}`, deck !== undefined);
  // The matchups and print tabs lay out their own columns, each scrolling on its own.
  const fills = tab === "/decks/$deckId/matchups" || tab === "/decks/$deckId/print";
  if (deck === undefined) {
    if (error === null) return null;
    return (
      <main className={classes.content} role="alert">
        <Text mb="md">{errorMessage(error)}</Text>
        <LinkButton to="/decks">Back to Decks</LinkButton>
      </main>
    );
  }
  return (
    <>
      <Banner
        title={deck.name}
        subtitle={`${deck.hero}, ${FORMAT_NAMES[deck.format]}`}
        hero={deck.hero}
      >
        <PitchBar zones={deck.zones} />
      </Banner>
      <div className={classes.row}>
        <nav className={classes.tabs} aria-label="Deck pages">
          {DECK_TABS.map((tab) => (
            <Link key={tab.to} to={tab.to} params={{ deckId }} className={classes.tab}>
              {tab.label}
            </Link>
          ))}
        </nav>
        <Button variant="default" size="xs" disabled title="Not in the new app yet">
          Update from Fabrary
        </Button>
        <LinkButton to="/decks/$deckId/print" params={{ deckId }} size="xs">
          Export PDF
        </LinkButton>
      </div>
      {deck.problem !== null && (
        <Alert color="red" radius={0}>
          {deck.problem}
        </Alert>
      )}
      <main
        className={fills ? `${classes.content} ${classes.fill}` : classes.content}
        data-scroll
        {...scroll}
      >
        <Outlet />
      </main>
    </>
  );
}
