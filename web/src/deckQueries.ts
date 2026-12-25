import type { Query, QueryClient } from "@tanstack/react-query";

/** The key and the scope name of every mutation that edits a deck's plans: they run in turn. */
export const MUTATION = "plan-edit";

/** Calls to mark as old with `invalidateDeck`: only the plans' own pages. */
export const PLAN_PAGES: ReadonlySet<string> = new Set(["matchup"]);

/** What an edit of one plan can change beside that plan's own page (its answer is the new page). */
export const AROUND_PLAN: ReadonlySet<string> = new Set([
  "matchups",
  "sharedRules",
  "matchupNewCards",
]);

/** Everything the matchups tab shows. */
// The box of new cards (`newCards`) is left out: it stands above the cards, which must not move
// under a click, so it is fetched again when another plan opens (`NewCards`).
export const MATCHUPS_TAB: ReadonlySet<string> = new Set([
  ...AROUND_PLAN,
  ...PLAN_PAGES,
  "matchupGrid",
]);

/** Matches the queries of one deck, of the named calls only when given. */
function ofDeck(deckId: number, calls?: ReadonlySet<string>) {
  return {
    predicate: ({ queryKey }: Query) => {
      const call = queryKey[0] as { _id?: string; path?: { deck_id?: number } } | undefined;
      return call?.path?.deck_id === deckId && (calls === undefined || calls.has(String(call._id)));
    },
  };
}

/**
 * Mark the answers about this deck as old, of the named calls only when given. The screens that
 * are open fetch again; the others do it when they open.
 */
export function invalidateDeck(
  queryClient: QueryClient,
  deckId: number,
  calls?: ReadonlySet<string>,
): Promise<void> {
  return queryClient.invalidateQueries(ofDeck(deckId, calls));
}

/** Drop every answer about a deleted deck, so that going back doesn't open it again. */
export function forgetDeck(queryClient: QueryClient, deckId: number): void {
  queryClient.removeQueries(ofDeck(deckId));
}
