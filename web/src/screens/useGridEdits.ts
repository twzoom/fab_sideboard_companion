import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { setPlanCopies, setPlanEquipment } from "../client/sdk.gen";
import type { CardOut } from "../client/types.gen";
import { cardId, MUTATION, type PlanRef } from "./usePlanEdits";
import { refreshMatchups } from "./useShare";

/** The key of a plan in the grid's own maps. */
export function planId(plan: PlanRef): string {
  return `${plan.hero}|${plan.kind}|${plan.name}`;
}

type Pending<T> = Record<string, Record<string, T>>;

/** What was asked for and not yet saved, by row, then by `planId`. */
function usePending<T>() {
  const [values, setValues] = useState<Pending<T>>({});
  return {
    values,
    put: (row: string, plan: string, value: T) =>
      setValues((now) => ({ ...now, [row]: { ...now[row], [plan]: value } })),
    /** Drop `value`; a newer one of the same cell stays. */
    drop: (row: string, plan: string, value: T) =>
      setValues((now) => {
        if (now[row]?.[plan] !== value) return now;
        const { [plan]: _saved, ...rest } = now[row];
        const { [row]: _row, ...others } = now;
        return Object.keys(rest).length === 0 ? others : { ...others, [row]: rest };
      }),
  };
}

/**
 * The grid's edits. They queue with every other edit of the deck (same scope as `usePlanEdits`),
 * a change shows at once and goes back to the server's when the save fails, and the grid is
 * fetched once after the last queued edit settled, not once per press.
 *
 * `counts` holds the copies asked for and not yet saved, by `cardId`, and `items` the
 * equipment, by the slot's row key; both then by `planId`.
 */
export function useGridEdits(deckId: number, report: (error: unknown) => void) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const counts = usePending<number>();
  const items = usePending<CardOut>();
  const act = useMutation({
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: () => Promise<unknown>) => call(),
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey: [MUTATION, deckId] }) <= 1) {
        // Returned, so the change stays until the grid shows the saved one.
        return refreshMatchups(queryClient, deckId);
      }
    },
  });

  return {
    counts: counts.values,
    items: items.values,
    setCopies: (plan: PlanRef, card: CardOut, count: number) => {
      const cell = [cardId(card), planId(plan), count] as const;
      report(undefined);
      counts.put(...cell);
      act
        .mutateAsync(() =>
          setPlanCopies({
            path,
            body: { plan, card: card.name, pitch: card.pitch, count },
            throwOnError: true,
          }),
        )
        .catch(report)
        .finally(() => counts.drop(...cell));
    },
    setEquipment: (plan: PlanRef, row: string, worn: CardOut, replacement: CardOut) => {
      const cell = [row, planId(plan), replacement] as const;
      report(undefined);
      items.put(...cell);
      act
        .mutateAsync(() =>
          setPlanEquipment({
            path,
            body: { plan, worn: worn.name, replacement: replacement.name },
            throwOnError: true,
          }),
        )
        .catch(report)
        .finally(() => items.drop(...cell));
    },
  };
}
