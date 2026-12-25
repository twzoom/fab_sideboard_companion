import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { setPlanCopies, setPlanEquipment } from "../client/sdk.gen";
import type { CardOut } from "../client/types.gen";
import { MUTATION, refreshMatchups } from "../deckQueries";
import { cardId, type PlanRef } from "./usePlanEdits";
import { type ShareAgain, useShareAgain } from "./useShare";

/** The key of a plan in the grid's own maps. */
export function planId(plan: PlanRef): string {
  return `${plan.hero}|${plan.kind}|${plan.name}`;
}

/** One value by row, then by `planId`. */
type Cells<T> = Record<string, Record<string, T>>;

function withCell<T>(cells: Cells<T>, row: string, plan: string, value: T | undefined): Cells<T> {
  const { [plan]: _old, ...rest } = cells[row] ?? {};
  const { [row]: _row, ...others } = cells;
  const next: Record<string, T> = value === undefined ? rest : { ...rest, [plan]: value };
  return Object.keys(next).length === 0 ? others : { ...others, [row]: next };
}

/**
 * What was asked for and is not in the fetched grid yet. A saved value stays until the grid is
 * fetched after it (`settle`): with more edits queued that is later than its own answer.
 */
function usePending<T>() {
  const [values, setValues] = useState<Cells<T>>({});
  const saved = useRef(new Map<string, { row: string; plan: string; value: T }>());
  const change = (row: string, plan: string, from: T, to: T | undefined) =>
    setValues((now) => (now[row]?.[plan] === from ? withCell(now, row, plan, to) : now));
  return {
    values,
    put: (row: string, plan: string, value: T) =>
      setValues((now) => withCell(now, row, plan, value)),
    save: (row: string, plan: string, value: T) => {
      saved.current.set(`${row}|${plan}`, { row, plan, value });
    },
    /** Go back from a refused value to the last saved one; a newer one of the cell stays. */
    refuse: (row: string, plan: string, value: T) =>
      change(row, plan, value, saved.current.get(`${row}|${plan}`)?.value),
    settle: () => {
      for (const { row, plan, value } of saved.current.values())
        change(row, plan, value, undefined);
      saved.current.clear();
    },
  };
}

/**
 * The grid's edits. They queue with every other edit of the deck (same scope as `usePlanEdits`),
 * a change shows at once and goes back to the server's when the save fails, and the grid is
 * fetched once after the last queued edit settled, not once per press.
 *
 * `counts` holds the copies not in the fetched grid yet, by `cardId`, and `items` the
 * equipment, by the slot's row key; both then by `planId`.
 */
export function useGridEdits(deckId: number, report: (error: unknown) => void) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const counts = usePending<number>();
  const items = usePending<CardOut>();
  const shareAgain = useShareAgain(deckId);
  const { mutate } = useMutation({
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: () => Promise<unknown>) => call(),
    onSettled: async () => {
      if (queryClient.isMutating({ mutationKey: [MUTATION, deckId] }) > 1) return;
      // Awaited, so the next edit waits and the changes stay until the grid shows them.
      await refreshMatchups(queryClient, deckId);
      counts.settle();
      items.settle();
    },
  });

  function run<T>(
    pending: ReturnType<typeof usePending<T>>,
    cell: readonly [row: string, plan: string, value: T],
    call: () => Promise<unknown>,
  ) {
    report(undefined);
    pending.put(...cell);
    mutate(async () => {
      try {
        await call();
      } catch (failed) {
        pending.refuse(...cell);
        report(failed);
        throw failed;
      }
      pending.save(...cell);
    });
  }

  return {
    counts: counts.values,
    items: items.values,
    setCopies: (plan: PlanRef, card: CardOut, count: number) =>
      run(counts, [cardId(card), planId(plan), count], () =>
        setPlanCopies({
          path,
          body: { plan, card: card.name, pitch: card.pitch, count },
          throwOnError: true,
        }),
      ),
    /** Set the copies in every plan that shares the swap; `count` is what `plan` plays then. */
    setEverywhere: (plan: PlanRef, count: number, what: ShareAgain) =>
      run(counts, [cardId(what.card), planId(plan), count], () => shareAgain(what)),
    setEquipment: (plan: PlanRef, row: string, worn: CardOut, replacement: CardOut) =>
      run(items, [row, planId(plan), replacement], () =>
        setPlanEquipment({
          path,
          body: { plan, worn: worn.name, replacement: replacement.name },
          throwOnError: true,
        }),
      ),
  };
}
