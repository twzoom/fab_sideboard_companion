import type { Query, QueryClient } from "@tanstack/react-query";

/** The key and the scope name of every mutation that edits a deck's plans: they run in turn. */
export const MUTATION = "plan-edit";

/** What an edit of one plan can change beside that plan's own page. */
const AROUND_PLAN = new Set(["matchups", "sharedRules", "matchupNewCards"]);

// The box of new cards (`newCards`) is left out: it stands above the cards, which must not move
// under a click, so it is fetched again when another plan opens (`NewCards`).
const MATCHUP_CALLS = new Set([...AROUND_PLAN, "matchup", "matchupGrid"]);

/** Matches the queries of one deck, of the named calls only when given. */
function ofDeck(deckId: number, calls?: ReadonlySet<string>) {
  return {
    predicate: ({ queryKey }: Query) => {
      const call = queryKey[0] as { _id?: string; path?: { deck_id?: number } } | undefined;
      return call?.path?.deck_id === deckId && (calls === undefined || calls.has(String(call._id)));
    },
  };
}

/** Mark every answer about this deck as old; the screens that are open fetch again. */
export function refreshDeck(queryClient: QueryClient, deckId: number): Promise<void> {
  return queryClient.invalidateQueries(ofDeck(deckId));
}

/**
 * Mark everything the matchups tab shows of this deck as old. The screens that are open fetch
 * again; the others do it when they open.
 */
export function refreshMatchups(queryClient: QueryClient, deckId: number): Promise<void> {
  return queryClient.invalidateQueries(ofDeck(deckId, MATCHUP_CALLS));
}

/** The same after an edit whose answer is the plan's new page. */
export function refreshAroundPlan(queryClient: QueryClient, deckId: number): Promise<void> {
  return queryClient.invalidateQueries(ofDeck(deckId, AROUND_PLAN));
}

/** Drop every answer about a deleted deck, so that going back doesn't open it again. */
export function forgetDeck(queryClient: QueryClient, deckId: number): void {
  queryClient.removeQueries(ofDeck(deckId));
}
