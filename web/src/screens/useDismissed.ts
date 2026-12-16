import { useState } from "react";
import type { OfferOut, SuggestionOut } from "../client/types.gen";

const PREFIX = "suggestions-dismissed:";

function read(deckId: number): Set<string> {
  try {
    const found: unknown = JSON.parse(window.localStorage.getItem(PREFIX + deckId) ?? "[]");
    return new Set(Array.isArray(found) ? found.filter((k) => typeof k === "string") : []);
  } catch {
    return new Set();
  }
}

function write(deckId: number, keys: Set<string>) {
  try {
    window.localStorage.setItem(PREFIX + deckId, JSON.stringify([...keys]));
  } catch {
    // Storage is full or off: the dismissal then lasts until the page closes.
  }
}

/** The ways of a suggestion that were not dismissed. */
export function offersShown(suggestion: SuggestionOut, dismissed: Set<string>): OfferOut[] {
  return suggestion.offers.filter(
    (offer) => !dismissed.has(offer.key) && !dismissed.has(offer.dismiss_key),
  );
}

/**
 * The suggestions this browser dismissed for the deck, by their dismiss key (the pattern key; a
 * merged tag way's also holds the count). A suggestion comes back when its pattern changes,
 * because its key then is another one.
 */
export function useDismissed(deckId: number) {
  const [held, setHeld] = useState(() => ({ deckId, keys: read(deckId) }));
  // Another deck keeps this component mounted: its own keys, not the last deck's.
  const dismissed = held.deckId === deckId ? held.keys : read(deckId);
  function change(next: Set<string>) {
    write(deckId, next);
    setHeld({ deckId, keys: next });
  }
  return {
    dismissed,
    dismiss: (keys: string[]) => change(new Set([...dismissed, ...keys])),
    restore: () => change(new Set()),
  };
}
