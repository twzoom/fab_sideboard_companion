import { SegmentedControl } from "@mantine/core";
import { useNavigate } from "@tanstack/react-router";

/** One matchup at a time, or all of them against the cards; the address says which. */
export function ViewToggle({ deckId, value }: { deckId: number; value: "one" | "all" }) {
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
      ]}
      onChange={(next) =>
        void (next === "all"
          ? navigate({ to: "/decks/$deckId/matchups/all", params })
          : navigate({ to: "/decks/$deckId/matchups", params, search: {} }))
      }
    />
  );
}
