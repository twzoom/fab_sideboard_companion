import type { ZoneOut } from "../client/types.gen";
import classes from "./Frame.module.css";

/** By pitch: 0 is a pitchless card. */
export const PITCH_COLORS = [
  { name: "pitchless", color: "#b8bdc7" },
  { name: "red", color: "#e0343c" },
  { name: "yellow", color: "#f3dd2f" },
  { name: "blue", color: "#2f9fe0" },
];

/** The colors of the main deck's cards (the zone `ZONE_TITLES` calls "Main"). */
export function PitchBar({ zones }: { zones: ZoneOut[] }) {
  const main = zones.find((zone) => zone.label === "Main");
  if (main === undefined) return null;
  const parts = PITCH_COLORS.map(({ name, color }, pitch) => {
    const cards = main.lines.filter((line) => line.key.pitch === pitch);
    return { name, color, count: cards.reduce((sum, line) => sum + line.count, 0) };
  }).filter((part) => part.count > 0);
  const label = parts.map((part) => `${part.count} ${part.name}`).join(", ");
  return (
    <div className={classes.pitchBar} role="img" aria-label={label} title={label}>
      {parts.map((part) => (
        <i key={part.name} style={{ flex: part.count, background: part.color }} />
      ))}
    </div>
  );
}
