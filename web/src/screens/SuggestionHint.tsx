import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { sharedRulesOptions } from "../client/@tanstack/react-query.gen";
import type { SuggestionOut } from "../client/types.gen";
import classes from "./SharedRules.module.css";
import { SuggestionLine } from "./SuggestionLine";
import { SuggestionPreview } from "./SuggestionPreview";
import { useDismissed } from "./useDismissed";
import { useSharedRuleEdits } from "./useSharedRules";

/**
 * The rule suggestions whose pattern includes this opponent, beside its plan, above the printed sheet. A failed
 * fetch shows nothing: a suggestion never blocks the plan.
 */
export function SuggestionHint({ deckId, hero }: { deckId: number; hero: string }) {
  const query = useQuery(sharedRulesOptions({ path: { deck_id: deckId } }));
  const edits = useSharedRuleEdits(deckId);
  const { dismissed, dismiss } = useDismissed(deckId);
  const [previewing, setPreviewing] = useState<SuggestionOut | null>(null);
  const found = (query.data?.suggestions ?? []).filter(
    (s) => s.hero_names.includes(hero) && !dismissed.has(s.key),
  );
  if (found.length === 0 && previewing === null) return null;
  return (
    <div className={classes.hint}>
      {found.map((suggestion) => (
        <SuggestionLine
          key={suggestion.key}
          suggestion={suggestion}
          showHeroes={false}
          onPreview={() => setPreviewing(suggestion)}
          onDismiss={() => dismiss(suggestion.key)}
        />
      ))}
      {previewing !== null && (
        <SuggestionPreview
          deckId={deckId}
          suggestion={previewing}
          edits={edits}
          onClose={() => setPreviewing(null)}
        />
      )}
    </div>
  );
}
