import { Alert, Button, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useMatches, useParams } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { errorMessage, FORMAT_NAMES } from "../api";
import { deckOptions } from "../client/@tanstack/react-query.gen";
import { NotFound } from "../screens/NotFound";
import { UpdateDialog } from "../screens/UpdateDialog";
import { Banner } from "./Banner";
import { DownloadButton } from "./DownloadButton";
import classes from "./Frame.module.css";
import { LinkButton } from "./links";
import { PendingBanner } from "./PendingBanner";
import { barCounts, PitchBar } from "./PitchBar";
import { useScrollMemory } from "./scrollMemory";
import { DECK_TABS, useDeckTab } from "./tabs";
import { type Ask, UnsavedAsk } from "./unsavedChanges";

/** A deck's pages: its banner with the tabs, and the open tab. */
export function DeckFrame() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  // Fifteen digits stay exact in JavaScript and below the API's largest id.
  if (!/^[1-9]\d{0,14}$/.test(deckId)) return <NotFound />;
  // Another deck starts anew: unsaved text, answers and previews belong to the one they were made in.
  return <OpenDeck key={deckId} deckId={deckId} />;
}

function OpenDeck({ deckId }: { deckId: string }) {
  const { data: deck, error } = useQuery(deckOptions({ path: { deck_id: Number(deckId) } }));
  const tab = useDeckTab();
  const [updating, setUpdating] = useState(false);
  const unsaved = useRef<Ask | null>(null);
  const update = async () => {
    if ((await unsaved.current?.(true)) !== false) setUpdating(true);
  };
  const onReview = useMatches({
    select: (matches) => matches.at(-1)?.fullPath.startsWith("/decks/$deckId/review") ?? false,
  });
  const scroll = useScrollMemory(`${deckId}|${tab}`, deck !== undefined);
  // The matchups and print tabs lay out their own columns, each scrolling on its own.
  const fills = !onReview && (tab === "/decks/$deckId/matchups" || tab === "/decks/$deckId/print");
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
        beside={
          <>
            <nav className={classes.tabs} aria-label="Deck pages">
              {DECK_TABS.map((tab) => (
                <Link key={tab.to} to={tab.to} params={{ deckId }} className={classes.tab}>
                  {tab.label}
                </Link>
              ))}
              {deck.review_pending && (
                <Link to="/decks/$deckId/review" params={{ deckId }} className={classes.tab}>
                  Review
                </Link>
              )}
            </nav>
            <Button
              variant="default"
              size="xs"
              disabled={deck.review_pending}
              title={deck.review_pending ? "A review is pending" : undefined}
              onClick={() => void update()}
            >
              Update from Fabrary
            </Button>
            <DownloadButton key={deck.deck_id} deckId={deck.deck_id} deckName={deck.name} />
          </>
        }
      >
        <PitchBar counts={barCounts(deck.zones)} />
      </Banner>
      {deck.review_pending && !onReview && <PendingBanner deckId={deck.deck_id} />}
      {updating && <UpdateDialog deckId={deck.deck_id} onClose={() => setUpdating(false)} />}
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
        <UnsavedAsk value={unsaved}>
          <Outlet />
        </UnsavedAsk>
      </main>
    </>
  );
}
