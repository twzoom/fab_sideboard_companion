import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { matchupQueryKey } from "../client/@tanstack/react-query.gen";
import {
  acknowledgeFlag,
  acknowledgePair,
  pickHero,
  setPlanCopies,
  setPlanEquipment,
  setPlanNote,
  setPlanTurnOrder,
  withdrawFlag,
  withdrawPair,
} from "../client/sdk.gen";
import type {
  CardOut,
  FlagViewOut,
  GridOut,
  MatchupOut,
  PlanKind,
  PlanOut,
  TurnOrder,
} from "../client/types.gen";
import { AROUND_PLAN, invalidateDeck, MATCHUPS_TAB, MUTATION } from "../deckQueries";
import { type ShareAgain, useShareAgain } from "./useShare";

/** A plan as the API's queries and bodies name it. */
export interface PlanRef {
  hero: string;
  kind: PlanKind;
  name: string;
}

export function planRef(plan: PlanOut): PlanRef {
  return { hero: plan.hero, kind: plan.kind, name: plan.name };
}

export function samePlan(a: PlanRef, b: PlanRef): boolean {
  return a.hero === b.hero && a.kind === b.kind && a.name === b.name;
}

export function cardId(card: CardOut): string {
  return `${card.name}|${card.pitch}`;
}

type Call = () => Promise<{ data: MatchupOut }>;

/**
 * Every edit of one plan. The server does every rule and answers with the whole plan, which
 * goes into the cache as it is. Edits of a deck run one at a time, so a slow answer can't
 * overwrite a newer one; the list is fetched again once the last of them has settled.
 *
 * Errors go to `report`, held above the editor (which is remounted per plan), so a save that
 * fails after a switch still says so. A copy count shows at once (`counts`) and goes back to the server's number when its save
 * fails. Equipment, turn order and flags wait for the server; the note's text is the
 * editor's own until the save is answered, and its failure is the editor's to show.
 */
export function usePlanEdits(deckId: number, plan: PlanRef, report: (error: unknown) => void) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const [counts, setCounts] = useState<Record<string, number>>({});
  /** The number of the last edit of each card's copies. */
  const newest = useRef(new Map<string, number>());
  const again = useShareAgain(deckId);
  /** Whether no other edit of the deck waits behind the one that just settled. */
  const last = () => queryClient.isMutating({ mutationKey: [MUTATION, deckId] }) <= 1;
  const act = useMutation({
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: Call) => call().then((answer) => answer.data),
    onSuccess: (page) => {
      queryClient.setQueryData(matchupQueryKey({ path, query: planRef(page.plan) }), page);
    },
    onSettled: () => {
      if (!last()) return;
      // The answer was the plan's new page: what it shows is the server's state.
      again.settle();
      // A swap can also make or end a pattern the suggestions on the plans show.
      void invalidateDeck(queryClient, deckId, AROUND_PLAN);
    },
  });
  const everywhere = useMutation({
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: () => Promise<GridOut>) => call(),
    // The answer is the grid. Awaited, so the count asked for stays until this plan's page shows it.
    onSettled: async () => {
      if (!last()) {
        const queryKey = matchupQueryKey({ path, query: plan });
        await queryClient.invalidateQueries({ queryKey });
        return;
      }
      await invalidateDeck(queryClient, deckId, MATCHUPS_TAB);
      if (last()) again.settle();
    },
  });

  /**
   * Show `count` until `save` is answered; a newer edit of the card stays, also when it asks for
   * the same count.
   */
  function hold(card: CardOut, count: number, save: Promise<unknown>) {
    const id = cardId(card);
    const edit = (newest.current.get(id) ?? 0) + 1;
    newest.current.set(id, edit);
    setCounts((now) => ({ ...now, [id]: count }));
    void save.finally(() => {
      if (newest.current.get(id) !== edit) return;
      setCounts(({ [id]: _saved, ...rest }) => rest);
    });
  }

  /** Run one edit; `undefined` when it failed (`error` says why). */
  function run(call: Call): Promise<MatchupOut | undefined> {
    report(undefined);
    return act.mutateAsync(call).catch((failed: unknown) => {
      report(failed);
      return undefined;
    });
  }
  const body = { plan };
  return {
    report,
    /** The copy counts asked for and not yet saved, by `cardId`. */
    counts,
    setCopies: (card: CardOut, count: number) =>
      hold(
        card,
        count,
        run(() =>
          setPlanCopies({
            path,
            body: { ...body, card: card.name, pitch: card.pitch, count },
            throwOnError: true,
          }),
        ),
      ),
    /** Set the copies in every plan that shares the swap; `count` is what this plan plays then. */
    setEverywhere: (count: number, what: ShareAgain) => {
      report(undefined);
      hold(what.card, count, everywhere.mutateAsync(again.step(what)).catch(report));
    },
    setEquipment: (worn: CardOut, replacement: CardOut) =>
      run(() =>
        setPlanEquipment({
          path,
          body: { ...body, worn: worn.name, replacement: replacement.name },
          throwOnError: true,
        }),
      ),
    /** Save the note in turn with the other edits; rejects instead of calling `report`. */
    saveNote: (text: string) =>
      act.mutateAsync(() => setPlanNote({ path, body: { ...body, text }, throwOnError: true })),
    setTurnOrder: (order: TurnOrder | null) =>
      run(() => setPlanTurnOrder({ path, body: { ...body, order }, throwOnError: true })),
    acknowledge: (flag: FlagViewOut) =>
      run(() =>
        flag.pair === null
          ? acknowledgeFlag({
              path,
              body: { ...body, fingerprint: flag.fingerprint },
              throwOnError: true,
            })
          : acknowledgePair({ path, body: { ...body, ...flag.pair }, throwOnError: true }),
      ),
    withdraw: (flag: FlagViewOut) =>
      run(() =>
        flag.pair === null
          ? withdrawFlag({
              path,
              body: { ...body, fingerprint: flag.fingerprint },
              throwOnError: true,
            })
          : withdrawPair({ path, body: { ...body, ...flag.pair }, throwOnError: true }),
      ),
    pickHero: (hero: string) =>
      run(() => pickHero({ path, body: { ...body, hero }, throwOnError: true })),
  };
}
