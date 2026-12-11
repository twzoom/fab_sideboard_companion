import { useState } from "react";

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

/**
 * The suggestions this browser dismissed for the deck, by their pattern key. A suggestion
 * comes back when its pattern changes, because its key then is another one.
 */
export function useDismissed(deckId: number) {
  const [dismissed, setDismissed] = useState(() => read(deckId));
  function change(next: Set<string>) {
    write(deckId, next);
    setDismissed(next);
  }
  return {
    dismissed,
    dismiss: (key: string) => change(new Set(dismissed).add(key)),
    restore: () => change(new Set()),
  };
}
