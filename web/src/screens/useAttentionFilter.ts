import { useState } from "react";
import type { MatchupRowOut, PlanOut } from "../client/types.gen";

export const rowKey = (plan: PlanOut) => `${plan.hero}|${plan.kind}|${plan.name}`;

export const needsAttention = (row: MatchupRowOut) =>
  row.status === "needs_attention" || row.without_hero;

/**
 * The "Needs attention" filter of the list. A row that stops needing attention stays until
 * another plan is opened (`openKey`), so that the plan being fixed doesn't leave the list.
 */
export function useAttentionFilter(rows: MatchupRowOut[], openKey: string) {
  const [on, setOn] = useState(false);
  const needing = rows.filter(needsAttention).map((row) => rowKey(row.plan));
  const [held, setHeld] = useState(() => ({ openKey, keys: new Set(needing) }));
  // Adjusted while rendering, so no frame shows the list without the row.
  if (held.openKey !== openKey) setHeld({ openKey, keys: new Set(needing) });
  else if (needing.some((key) => !held.keys.has(key))) {
    setHeld({ openKey, keys: new Set([...held.keys, ...needing]) });
  }
  return {
    on,
    count: needing.length,
    toggle: () => {
      setHeld({ openKey, keys: new Set(needing) });
      setOn(!on);
    },
    shows: (row: MatchupRowOut) => !on || held.keys.has(rowKey(row.plan)),
  };
}
