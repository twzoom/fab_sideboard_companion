import type { ZoneOut } from "../client/types.gen";
import classes from "./Frame.module.css";

/** By pitch: 0 is a pitchless card. */
export const PITCH_COLORS = [
  { name: "pitchless", color: "var(--app-pitchless)" },
  { name: "red", color: "#e0343c" },
  { name: "yellow", color: "#f3dd2f" },
  { name: "blue", color: "#2f9fe0" },
];

/** The main deck's copies by pitch, from its zones (the zone `ZONE_TITLES` calls "Main"). */
export function mainPitchCounts(zones: ZoneOut[]): number[] | undefined {
  const main = zones.find((zone) => zone.label === "Main");
  if (main === undefined) return undefined;
  return PITCH_COLORS.map((_, pitch) =>
    main.lines
      .filter((line) => line.key.pitch === pitch)
      .reduce((sum, line) => sum + line.count, 0),
  );
}

/** The colors of the main deck's cards, `counts` by pitch (none: no bar). */
export function PitchBar({ counts }: { counts: number[] | undefined }) {
  if (counts === undefined || counts.length === 0) return null;
  const parts = PITCH_COLORS.map(({ name, color }, pitch) => ({
    name,
    color,
    count: counts[pitch] ?? 0,
  })).filter((part) => part.count > 0);
  const label = parts.map((part) => `${part.count} ${part.name}`).join(", ");
  return (
    <div className={classes.pitchBar} role="img" aria-label={label} title={label}>
      {parts.map((part) => (
        <i key={part.name} style={{ flex: part.count, background: part.color }} />
      ))}
    </div>
  );
}
