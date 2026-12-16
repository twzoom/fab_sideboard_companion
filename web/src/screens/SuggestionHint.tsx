import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { sharedRulesOptions } from "../client/@tanstack/react-query.gen";
import type { OfferOut } from "../client/types.gen";
import matchupClasses from "./Matchups.module.css";
import classes from "./SharedRules.module.css";
import { SuggestionLine } from "./SuggestionLine";
import { SuggestionPreview } from "./SuggestionPreview";
import { offersShown, useDismissed } from "./useDismissed";
import { useSharedRuleEdits } from "./useSharedRules";

/**
 * The rule suggestions whose pattern includes this opponent, behind one line on its plan that
 * says how many there are. A failed fetch shows nothing: a suggestion never blocks the plan.
 */
export function SuggestionHint({ deckId, hero }: { deckId: number; hero: string }) {
  const query = useQuery(sharedRulesOptions({ path: { deck_id: deckId } }));
  const edits = useSharedRuleEdits(deckId);
  const { dismissed, dismiss } = useDismissed(deckId);
  const [opened, setOpened] = useState(false);
  const [previewing, setPreviewing] = useState<OfferOut | null>(null);
  const id = useId();
  const found = (query.data?.suggestions ?? []).filter(
    (s) => s.hero_names.includes(hero) && offersShown(s, dismissed).length > 0,
  );
  if (found.length === 0 && previewing === null) return null;
  return (
    <div className={classes.hint}>
      {found.length > 0 && (
        <button
          type="button"
          className={matchupClasses.toggle}
          aria-expanded={opened}
          aria-controls={id}
          onClick={() => setOpened(!opened)}
        >
          <span aria-hidden>{opened ? "▾" : "▸"}</span>
          <span>{`${found.length} suggestion${found.length === 1 ? "" : "s"}`}</span>
        </button>
      )}
      <div id={id} hidden={!opened}>
        {found.map((suggestion) => (
          <SuggestionLine
            key={suggestion.offers[0]?.key}
            suggestion={suggestion}
            dismissed={dismissed}
            showHeroes={false}
            onPreview={setPreviewing}
            onDismiss={dismiss}
          />
        ))}
      </div>
      {previewing !== null && (
        <SuggestionPreview
          deckId={deckId}
          offer={previewing}
          edits={edits}
          onClose={() => setPreviewing(null)}
        />
      )}
    </div>
  );
}
