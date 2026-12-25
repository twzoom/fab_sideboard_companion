import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { matchupGridQueryKey } from "../client/@tanstack/react-query.gen";
import { shareSwap } from "../client/sdk.gen";
import type { CardOut, GridOut, PlanOut } from "../client/types.gen";
import { MUTATION, refreshMatchups } from "../deckQueries";
import { cardId } from "./usePlanEdits";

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
    mutationFn: (what: Share) =>
      shareSwap({
        path,
        body: {
          card: what.card.name,
          pitch: what.card.pitch,
          change: what.change,
          plans: what.plans,
          again: null,
        },
        throwOnError: true,
      }).then((answer) => answer.data),
    onSuccess: (grid: GridOut) => {
      queryClient.setQueryData(matchupGridQueryKey({ path }), grid);
      void refreshMatchups(queryClient, deckId);
    },
  });
}

/**
 * Share a swap again with a new count, in every plan it is on in. The callers queue it with their
 * own edits.
 *
 * Another count is another shared swap with its own id, so a call made before the last one was
 * answered still names the old one: it is followed to the swap that took its place.
 */
export function useShareAgain(deckId: number): (what: ShareAgain) => Promise<GridOut> {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const followed = useRef(new Map<string, string>());
  return async ({ card, swap, change }) => {
    const next = followed.current;
    let again = swap;
    for (let to = next.get(again); to !== undefined; to = next.get(again)) again = to;
    const { data: grid } = await shareSwap({
      path,
      body: { card: card.name, pitch: card.pitch, change, plans: [], again },
      throwOnError: true,
    });
    const now = grid.swaps.find((s) => s.change === change && cardId(s.card) === cardId(card));
    if (now !== undefined && now.id !== again) {
      // An id can come back with its count: it leads nowhere then, so this never runs in a circle.
      next.delete(now.id);
      next.set(again, now.id);
    }
    queryClient.setQueryData(matchupGridQueryKey({ path }), grid);
    return grid;
  };
}
