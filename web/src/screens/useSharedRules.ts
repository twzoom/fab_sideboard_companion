import { useMutation, useQueryClient } from "@tanstack/react-query";
import { sharedRulesQueryKey } from "../client/@tanstack/react-query.gen";
import {
  addGroup,
  applySuggestion,
  deleteSharedRule,
  editSharedRule,
  moveSharedRule,
  previewSuggestion,
  renameGroup,
  setGroupHeroes,
  setSharedRuleOn,
} from "../client/sdk.gen";
import type { PlanOut, PreviewOut, SharedRulesOut } from "../client/types.gen";
import { invalidateDeck, MATCHUPS_TAB, MUTATION } from "../deckQueries";

/** Whom a rule applies to, and the new counts of its lines (by the line's position). */
export interface RuleEdit {
  heroes: string[];
  opponent_tags: string[];
  classes_talents: string[];
  counts: { index: number; count: number }[];
}

/**
 * Every edit of the shared rules page. The server answers each with the whole page, which goes
 * into the cache as it is; the matchups tab is fetched again, since its plans may have changed.
 * They queue behind the plan edits of the deck.
 */
export function useSharedRuleEdits(deckId: number) {
  const queryClient = useQueryClient();
  const path = { deck_id: deckId };
  const page = useMutation({
    scope: { id: `${MUTATION}-${deckId}` },
    mutationFn: (call: () => Promise<{ data: SharedRulesOut }>) => call().then((r) => r.data),
    onSuccess: (data: SharedRulesOut) => {
      queryClient.setQueryData(sharedRulesQueryKey({ path }), data);
      void invalidateDeck(queryClient, deckId, MATCHUPS_TAB);
    },
  });
  const run = (call: () => Promise<{ data: SharedRulesOut }>) => page.mutateAsync(call);
  return {
    pending: page.isPending,
    edit: (ruleId: string, body: RuleEdit) =>
      run(() => editSharedRule({ path: { ...path, rule_id: ruleId }, body, throwOnError: true })),
    move: (ruleId: string, step: -1 | 1) =>
      run(() =>
        moveSharedRule({ path: { ...path, rule_id: ruleId }, body: { step }, throwOnError: true }),
      ),
    remove: (ruleId: string) =>
      run(() => deleteSharedRule({ path: { ...path, rule_id: ruleId }, throwOnError: true })),
    setOn: (ruleId: string, plan: PlanOut, on: boolean) =>
      run(() =>
        setSharedRuleOn({
          path: { ...path, rule_id: ruleId },
          body: { plan, on },
          throwOnError: true,
        }),
      ),
    addGroup: (name: string, heroes: string[]) =>
      run(() => addGroup({ path, body: { name, heroes }, throwOnError: true })),
    /** `change` gets the group's heroes once the edits before this one are saved. */
    changeGroup: (name: string, change: (heroes: string[]) => string[]) =>
      run(async () => {
        const now = queryClient.getQueryData<SharedRulesOut>(sharedRulesQueryKey({ path }));
        const before = now?.groups.find((group) => group.name === name)?.heroes ?? [];
        const heroes = change(before);
        const same =
          heroes.length === before.length && heroes.every((hero, at) => hero === before[at]);
        // A second click on the same hero has nothing left to do.
        if (now !== undefined && same) return { data: now };
        return setGroupHeroes({ path, body: { name, heroes }, throwOnError: true });
      }),
    renameGroup: (name: string, next: string) =>
      run(() => renameGroup({ path, body: { name, new_name: next }, throwOnError: true })),
    apply: (draft: string, keep: PlanOut[]) =>
      run(() => applySuggestion({ path, body: { draft, keep }, throwOnError: true })),
  };
}

/** What accepting a suggestion would change; nothing is saved by asking. */
export function previewOf(
  deckId: number,
  key: string,
  tagName: string | null,
): Promise<PreviewOut> {
  return previewSuggestion({
    path: { deck_id: deckId },
    body: { key, tag_name: tagName },
    throwOnError: true,
  }).then((answer) => answer.data);
}
