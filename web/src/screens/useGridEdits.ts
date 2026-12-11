import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { setPlanCopies } from "../client/sdk.gen";
import type { CardOut } from "../client/types.gen";
import { cardId, MUTATION, type PlanRef } from "./usePlanEdits";
import { refreshMatchups } from "./useShare";

/** The key of a plan in the grid's own maps. */
export function planId(plan: PlanRef): string {
  return `${plan.hero}|${plan.kind}|${plan.name}`;
}

/**
 * The grid's copy edits. They queue with every other edit of the deck (same scope as
 * `usePlanEdits`), a count shows at once and goes back to the server's when the save fails, and
 * the grid is fetched once after the last queued edit settled, not once per press.
 *
 * `counts` holds the counts asked for and not yet saved: by `cardId`, then by `planId`.
 */
export function useGridEdits(deckId: number, report: (error: unknown) => void) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const [counts, setCounts] = useState<Record<string, Record<string, number>>>({});
  const act = useMutation({
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: () => Promise<unknown>) => call(),
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey: [MUTATION, deckId] }) <= 1) {
        // Returned, so the count stays until the grid shows the saved one.
        return refreshMatchups(queryClient, deckId);
      }
    },
  });

  function forget(card: string, plan: string, count: number) {
    setCounts((now) => {
      if (now[card]?.[plan] !== count) return now;
      const { [plan]: _saved, ...rest } = now[card];
      const { [card]: _row, ...others } = now;
      return Object.keys(rest).length === 0 ? others : { ...others, [card]: rest };
    });
  }

  return {
    counts,
    setCopies: (plan: PlanRef, card: CardOut, count: number) => {
      const id = cardId(card);
      const key = planId(plan);
      report(undefined);
      setCounts((now) => ({ ...now, [id]: { ...now[id], [key]: count } }));
      act
        .mutateAsync(() =>
          setPlanCopies({
            path,
            body: { plan, card: card.name, pitch: card.pitch, count },
            throwOnError: true,
          }),
        )
        .catch(report)
        .finally(() => forget(id, key, count));
    },
  };
}
