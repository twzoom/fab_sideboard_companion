import { useMatches } from "@tanstack/react-router";

/** The three places of a deck, in the order of its tabs. */
export const DECK_TABS = [
  { to: "/decks/$deckId/deck", label: "Deck" },
  { to: "/decks/$deckId/matchups", label: "Matchups" },
  { to: "/decks/$deckId/print", label: "Print" },
] as const;

export type DeckTabPath = (typeof DECK_TABS)[number]["to"];

/** The open deck tab, so that switching decks stays on it. */
export function useDeckTab(): DeckTabPath {
  const open = useMatches({ select: (matches): string | undefined => matches.at(-1)?.fullPath });
  return DECK_TABS.find((tab) => open?.startsWith(tab.to))?.to ?? "/decks/$deckId/deck";
}
