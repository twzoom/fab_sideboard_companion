import { forgetScroll } from "../frame/scrollMemory";

/** Which main deck rows a grid shows: all of them, and those kept after an edit. */
export interface GridRows {
  all: boolean;
  kept: ReadonlySet<string>;
}

/**
 * The rows each deck's grid showed last, kept with its scroll position while the app is open:
 * without them the position would point at other rows.
 */
const shown = new Map<number, GridRows>();

/** The grid's place in the scroll memory. */
export function gridScrollKey(deckId: number): string {
  return `${deckId}|all-matchups`;
}

export function savedRows(deckId: number): GridRows {
  return shown.get(deckId) ?? { all: false, kept: new Set() };
}

export function saveRows(deckId: number, rows: GridRows): void {
  shown.set(deckId, rows);
}

/** Open the deck's grid at its top with the usual rows next time, as the view switch does. */
export function forgetGridPlace(deckId: number): void {
  shown.delete(deckId);
  forgetScroll(gridScrollKey(deckId));
}
