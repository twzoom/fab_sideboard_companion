import { Badge, Button, Group, Modal, Text } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { errorMessage, FORMAT_NAMES } from "../api";
import {
  decksOptions,
  decksQueryKey,
  deleteDeckMutation,
} from "../client/@tanstack/react-query.gen";
import type { DeckSummaryOut } from "../client/types.gen";
import { forgetDeck } from "../deckQueries";
import { Banner } from "../frame/Banner";
import decksDark from "../frame/decksBanner.jpg";
import decksLight from "../frame/decksBannerLight.jpg";
import frame from "../frame/Frame.module.css";
import { LinkButton } from "../frame/links";
import { PitchBar } from "../frame/PitchBar";
import { DECK_TABS } from "../frame/tabs";
import classes from "./Decks.module.css";
import { ImportBox } from "./ImportBox";

/** The saved decks. */
export function Decks() {
  const picker = useRef<HTMLButtonElement>(null);
  const { data: decks, error } = useQuery(decksOptions());
  if (decks === undefined) {
    if (error === null) return null;
    return (
      <main className={frame.content} role="alert">
        {errorMessage(error)}
      </main>
    );
  }
  const first = decks.length === 0;
  return (
    <>
      <Banner
        scene={{ dark: decksDark, light: decksLight }}
        title={first ? "Welcome" : "Decks"}
        subtitle={
          first
            ? "Turn a Fabrary deck into printed sideboard notes."
            : decks.length === 1
              ? "1 deck"
              : `${decks.length} decks`
        }
      />
      <div className={classes.strip}>
        <Text size="sm" c="dimmed" className={classes.stripText}>
          {first ? (
            "Open your deck on Fabrary and export a registration PDF or card list."
          ) : (
            <>
              To update a saved deck, open it and choose <b>Update from Fabrary</b>.
            </>
          )}
        </Text>
        {!first && (
          <Button
            size="xs"
            ml="auto"
            style={{ flexShrink: 0 }}
            onClick={() => picker.current?.focus()}
          >
            Import new deck
          </Button>
        )}
      </div>
      <main className={frame.content} data-scroll>
        {decks.map((deck) => (
          <DeckRow key={deck.deck_id} deck={deck} />
        ))}
        <ImportBox first={first} picker={picker} />
      </main>
    </>
  );
}

function DeckRow({ deck }: { deck: DeckSummaryOut }) {
  const params = { deckId: String(deck.deck_id) };
  const [asking, setAsking] = useState(false);
  const queryClient = useQueryClient();
  const remove = useMutation({
    ...deleteDeckMutation(),
    onSuccess: () => {
      forgetDeck(queryClient, deck.deck_id);
      return queryClient.invalidateQueries({ queryKey: decksQueryKey() });
    },
  });
  return (
    <div className={classes.deck}>
      <Banner
        title={
          <Link to="/decks/$deckId/matchups" params={params} className={classes.name}>
            {deck.name}
          </Link>
        }
        subtitle={`${deck.hero}, ${FORMAT_NAMES[deck.format]}`}
        hero={deck.hero}
        footer={
          <>
            {deck.review_pending && <Badge color="amber">Update to review</Badge>}
            {DECK_TABS.map((tab) => (
              <LinkButton key={tab.to} to={tab.to} params={params} variant="default" size="xs">
                {tab.label}
              </LinkButton>
            ))}
            <Button
              variant="subtle"
              color="red"
              size="xs"
              ml="auto"
              onClick={() => setAsking(true)}
            >
              Delete
            </Button>
          </>
        }
      >
        <PitchBar counts={deck.pitch_counts} />
      </Banner>
      <Modal opened={asking} onClose={() => setAsking(false)} title={`Delete ${deck.name}?`}>
        <Text size="sm">
          This deletes the deck with its versions and matchups. It can't be undone.
        </Text>
        {remove.isError && (
          <Text size="sm" c="red" role="alert" mt="sm">
            {errorMessage(remove.error)}
          </Text>
        )}
        <Group justify="flex-end" mt="md">
          <Button variant="default" onClick={() => setAsking(false)}>
            Cancel
          </Button>
          <Button
            color="red"
            loading={remove.isPending}
            onClick={() =>
              remove.mutate(
                { path: { deck_id: deck.deck_id } },
                { onSuccess: () => setAsking(false) },
              )
            }
          >
            Delete deck
          </Button>
        </Group>
      </Modal>
    </div>
  );
}
