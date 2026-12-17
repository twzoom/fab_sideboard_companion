import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  matchupQueryKey,
  matchupsQueryKey,
  sharedRulesQueryKey,
} from "../client/@tanstack/react-query.gen";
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
  MatchupOut,
  PlanKind,
  PlanOut,
  TurnOrder,
} from "../client/types.gen";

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

export const MUTATION = "plan-edit";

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
  const act = useMutation({
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: Call) => call().then((answer) => answer.data),
    onSuccess: (page) => {
      queryClient.setQueryData(matchupQueryKey({ path, query: planRef(page.plan) }), page);
    },
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey: [MUTATION, deckId] }) <= 1) {
        void queryClient.invalidateQueries({ queryKey: matchupsQueryKey({ path }) });
        // A swap can make or end a pattern the suggestions on the plans show.
        void queryClient.invalidateQueries({ queryKey: sharedRulesQueryKey({ path }) });
      }
    },
  });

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
    setCopies: (card: CardOut, count: number) => {
      const id = cardId(card);
      setCounts((now) => ({ ...now, [id]: count }));
      void run(() =>
        setPlanCopies({
          path,
          body: { ...body, card: card.name, pitch: card.pitch, count },
          throwOnError: true,
        }),
      ).finally(() =>
        setCounts((now) => {
          if (now[id] !== count) return now;
          const { [id]: _saved, ...rest } = now;
          return rest;
        }),
      );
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
