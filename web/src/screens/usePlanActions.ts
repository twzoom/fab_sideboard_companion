import { useMutation, useQueryClient } from "@tanstack/react-query";
import { matchupQueryKey } from "../client/@tanstack/react-query.gen";
import {
  acknowledgeEverywhere,
  createTarget,
  createVariant,
  deleteMatchup,
  renameVariant,
} from "../client/sdk.gen";
import type { MatchupOut, MatchupsOut } from "../client/types.gen";
import { MUTATION, type PlanRef } from "./usePlanEdits";

/**
 * The actions that make, rename or delete a plan, or change many at once. They join the queue of the plan edits (same
 * key and scope), so none runs while a copy count or note is still being saved against a plan
 * it changes. Afterwards every query of the deck is fetched again: a plan comes or goes in the
 * list, the grid, the shared rules, the print view and the deck summary alike.
 */
export function usePlanActions(deckId: number) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const settle = () =>
    queryClient.invalidateQueries({
      predicate: ({ queryKey }) => {
        const key = queryKey[0] as { path?: { deck_id?: number } } | undefined;
        return key?.path?.deck_id === deckId;
      },
    });
  const options = {
    mutationKey: [MUTATION, deckId],
    scope: { id: `${MUTATION}-${deckId}` },
    onSettled: settle,
  };
  const forget = (plan: PlanRef) =>
    queryClient.removeQueries({ queryKey: matchupQueryKey({ path, query: plan }) });

  const create = useMutation({
    ...options,
    mutationFn: (args: { plan: PlanRef; rules: string[] }) =>
      createVariant({
        path,
        body: { plan: args.plan, use_rules: args.rules },
        throwOnError: true,
      }).then((answer): MatchupOut => answer.data),
  });
  const rename = useMutation({
    ...options,
    mutationFn: (args: { plan: PlanRef; name: string }) =>
      renameVariant({
        path,
        body: { plan: args.plan, name: args.name },
        throwOnError: true,
      }).then((answer): MatchupOut => answer.data),
    onSuccess: (_page, args) => forget(args.plan),
  });
  const remove = useMutation({
    ...options,
    mutationFn: (plan: PlanRef) =>
      deleteMatchup({ path, query: plan, throwOnError: true }).then(
        (answer): MatchupsOut => answer.data,
      ),
    onSuccess: (_list, plan) => forget(plan),
  });
  const target = useMutation({
    ...options,
    mutationFn: (name: string) =>
      createTarget({ path, body: { name }, throwOnError: true }).then(
        (answer): MatchupOut => answer.data,
      ),
  });
  const everywhere = useMutation({
    ...options,
    mutationFn: (code: string) =>
      acknowledgeEverywhere({ path, body: { code }, throwOnError: true }).then(
        (answer): MatchupsOut => answer.data,
      ),
  });
  return {
    acknowledgeEverywhere: everywhere.mutateAsync,
    createVariant: create.mutateAsync,
    renameVariant: rename.mutateAsync,
    deleteMatchup: remove.mutateAsync,
    createTarget: target.mutateAsync,
    busy:
      create.isPending ||
      rename.isPending ||
      remove.isPending ||
      target.isPending ||
      everywhere.isPending,
  };
}
