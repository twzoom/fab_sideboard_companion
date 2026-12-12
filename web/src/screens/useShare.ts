import { type QueryClient, useMutation, useQueryClient } from "@tanstack/react-query";
import { matchupGridQueryKey } from "../client/@tanstack/react-query.gen";
import { shareSwap } from "../client/sdk.gen";
import type { CardOut, GridOut, PlanOut } from "../client/types.gen";
import { MUTATION } from "./usePlanEdits";

const MATCHUP_CALLS = new Set(["matchup", "matchups", "matchupGrid", "sharedRules"]);

/**
 * Mark everything the matchups tab shows of this deck as old. The screens that are open fetch
 * again; the others do it when they open.
 */
export function refreshMatchups(queryClient: QueryClient, deckId: number): Promise<void> {
  return queryClient.invalidateQueries({
    predicate: ({ queryKey }) => {
      const [call] = queryKey as [{ _id?: string; path?: { deck_id?: number } }];
      return call._id !== undefined && MATCHUP_CALLS.has(call._id) && call.path?.deck_id === deckId;
    },
  });
}

/** What one use of a swap in other matchups is told: which card, how many, which plans. */
export interface Share {
  card: CardOut;
  change: number;
  plans: PlanOut[];
}

/** The swap shared again with a new count, in the plans it is on in. */
export interface ShareAgain {
  card: CardOut;
  swap: string;
  change: number;
}

/**
 * Use a swap in more matchups. Shared swaps queue behind the plan edits of the deck, so one
 * never overtakes the other. The answer is the new grid.
 */
export function useShare(deckId: number) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  return useMutation({
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (what: Share | ShareAgain) =>
      shareSwap({
        path,
        body: {
          card: what.card.name,
          pitch: what.card.pitch,
          change: what.change,
          plans: "plans" in what ? what.plans : [],
          again: "swap" in what ? what.swap : null,
        },
        throwOnError: true,
      }).then((answer) => answer.data),
    onSuccess: (grid: GridOut) => {
      queryClient.setQueryData(matchupGridQueryKey({ path }), grid);
      void refreshMatchups(queryClient, deckId);
    },
  });
}
