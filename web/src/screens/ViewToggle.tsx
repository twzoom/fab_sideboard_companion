import { SegmentedControl } from "@mantine/core";
import { useNavigate } from "@tanstack/react-router";
import { forgetGridPlace } from "./gridPlace";

/**
 * One matchup at a time, all of them against the cards, or the shared rules and suggestions;
 * the address says which.
 */
export function ViewToggle({ deckId, value }: { deckId: number; value: "one" | "all" | "rules" }) {
  const navigate = useNavigate();
  const params = { deckId: String(deckId) };
  return (
    <SegmentedControl
      aria-label="Matchups view"
      size="xs"
      value={value}
      data={[
        { value: "one", label: "One matchup" },
        { value: "all", label: "All matchups" },
        { value: "rules", label: "Shared rules" },
      ]}
      onChange={(next) => {
        if (next === "all") forgetGridPlace(deckId);
        void (next === "all"
          ? navigate({ to: "/decks/$deckId/matchups/all", params })
          : next === "rules"
            ? navigate({ to: "/decks/$deckId/matchups/rules", params })
            : navigate({ to: "/decks/$deckId/matchups", params, search: {} }));
      }}
    />
  );
}
