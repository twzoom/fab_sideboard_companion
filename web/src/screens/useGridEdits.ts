import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { setPlanCopies, setPlanEquipment } from "../client/sdk.gen";
import type { CardOut } from "../client/types.gen";
import { invalidateDeck, MATCHUPS_TAB, MUTATION } from "../deckQueries";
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

/** One edit of a cell: the same value asked for twice is two edits. */
interface Edit<T> {
  row: string;
  plan: string;
  value: T;
}

/**
 * What was asked for and is not in the fetched grid yet. A saved value stays until the grid is
 * fetched after it (`settle`): with more edits queued that is later than its own answer.
 */
function usePending<T>() {
  const [values, setValues] = useState<Cells<T>>({});
  const saved = useRef(new Map<string, Edit<T>>());
  /** The edit each cell shows: only the end of that one may change the cell. */
  const newest = useRef(new Map<string, Edit<T>>());
  const id = ({ row, plan }: Edit<T>) => `${row}|${plan}`;
  function show(edit: Edit<T>, value: T | undefined) {
    setValues((now) => withCell(now, edit.row, edit.plan, value));
  }
  return {
    values,
    put: (edit: Edit<T>) => {
      newest.current.set(id(edit), edit);
      show(edit, edit.value);
    },
    save: (edit: Edit<T>) => {
      saved.current.set(id(edit), edit);
    },
    /** Go back from a refused value to the last saved one; a newer one of the cell stays. */
    refuse: (edit: Edit<T>) => {
      if (newest.current.get(id(edit)) !== edit) return;
      const before = saved.current.get(id(edit));
      if (before === undefined) newest.current.delete(id(edit));
      else newest.current.set(id(edit), before);
      show(edit, before?.value);
    },
    settle: () => {
      for (const edit of saved.current.values()) {
        if (newest.current.get(id(edit)) !== edit) continue;
        newest.current.delete(id(edit));
        show(edit, undefined);
      }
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
  const again = useShareAgain(deckId);
  const { mutate } = useMutation({
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: () => Promise<unknown>) => call(),
    onSettled: async () => {
      if (queryClient.isMutating({ mutationKey: [MUTATION, deckId] }) > 1) return;
      // Awaited, so the next edit waits and the changes stay until the grid shows them.
      await invalidateDeck(queryClient, deckId, MATCHUPS_TAB);
      counts.settle();
      items.settle();
      // An edit made meanwhile may go on from the swap of the last one.
      if (queryClient.isMutating({ mutationKey: [MUTATION, deckId] }) <= 1) again.settle();
    },
  });

  function run<T>(
    pending: ReturnType<typeof usePending<T>>,
    edit: Edit<T>,
    call: () => Promise<unknown>,
  ) {
    report(undefined);
    pending.put(edit);
    mutate(async () => {
      try {
        await call();
      } catch (failed) {
        pending.refuse(edit);
        report(failed);
        throw failed;
      }
      pending.save(edit);
    });
  }

  return {
    counts: counts.values,
    items: items.values,
    setCopies: (plan: PlanRef, card: CardOut, count: number) =>
      run(counts, { row: cardId(card), plan: planId(plan), value: count }, () =>
        setPlanCopies({
          path,
          body: { plan, card: card.name, pitch: card.pitch, count },
          throwOnError: true,
        }),
      ),
    /** Set the copies in every plan that shares the swap; `count` is what `plan` plays then. */
    setEverywhere: (plan: PlanRef, count: number, what: ShareAgain) =>
      run(counts, { row: cardId(what.card), plan: planId(plan), value: count }, again.step(what)),
    setEquipment: (plan: PlanRef, row: string, worn: CardOut, replacement: CardOut) =>
      run(items, { row, plan: planId(plan), value: replacement }, () =>
        setPlanEquipment({
          path,
          body: { plan, worn: worn.name, replacement: replacement.name },
          throwOnError: true,
        }),
      ),
  };
}
