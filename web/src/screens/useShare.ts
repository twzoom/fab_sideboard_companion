import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { matchupGridQueryKey } from "../client/@tanstack/react-query.gen";
import { shareSwap } from "../client/sdk.gen";
import type { CardOut, GridOut, PlanOut } from "../client/types.gen";
import { invalidateDeck, MATCHUPS_TAB, MUTATION } from "../deckQueries";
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
      void invalidateDeck(queryClient, deckId, MATCHUPS_TAB);
    },
  });
}

/**
 * Share a swap again with a new count, in every plan it is on in.
 *
 * Another count is another shared swap with its own id, so a step made before the last one is on
 * screen still names the old one. Such steps are one run, which knows the id its last answer gave.
 * A run ends (`settle`) once the screen shows the server's state: the server can bring an old id
 * back into use, and a later step on it must name exactly that one.
 */
export function useShareAgain(deckId: number) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  /** The open runs, by every id a step of them was shown. */
  const runs = useRef(new Map<string, { id: string }>());
  return {
    /** Call at the click: the returned call is the caller's to queue with its other edits. */
    step: ({ card, swap, change }: ShareAgain): (() => Promise<GridOut>) => {
      const run = runs.current.get(swap) ?? { id: swap };
      runs.current.set(swap, run);
      return async () => {
        const { data: grid } = await shareSwap({
          path,
          body: { card: card.name, pitch: card.pitch, change, plans: [], again: run.id },
          throwOnError: true,
        });
        const now = grid.swaps.find((s) => s.change === change && cardId(s.card) === cardId(card));
        if (now !== undefined) {
          run.id = now.id;
          runs.current.set(now.id, run);
        }
        queryClient.setQueryData(matchupGridQueryKey({ path }), grid);
        return grid;
      };
    },
    settle: () => runs.current.clear(),
  };
}
