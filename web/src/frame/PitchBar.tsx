import type { ZoneOut } from "../client/types.gen";
import classes from "./Frame.module.css";

/** By pitch, 0 to 4 (the index is the card's pitch). */
export const PITCH_COLORS = [
  { name: "0 pitch", color: "#f0f8ff" },
  { name: "red", color: "#e0343c" },
  { name: "yellow", color: "#f3dd2f" },
  { name: "blue", color: "#2f9fe0" },
  { name: "4 pitch", color: "#341539" },
];

const EQUIPMENT = { name: "equipment", color: "#616161" };

/** The bar's sections from left to right: pitch 0 to 4, then equipment. */
const SECTIONS = [...PITCH_COLORS, EQUIPMENT];

/** The zones that hold the loadout items and weapons (`ZONE_TITLES` of the services). */
const EQUIPMENT_ZONES = ["Main-deck equipment", "Sideboard equipment"];

const sum = (counts: number[]) => counts.reduce((total, count) => total + count, 0);

/**
 * The bar's counts from the deck's zones: the main deck's copies by pitch 0 to 4,
 * then every loadout item and weapon (the zone `ZONE_TITLES` calls "Main" is the main deck).
 */
export function barCounts(zones: ZoneOut[]): number[] | undefined {
  const main = zones.find((zone) => zone.label === "Main");
  if (main === undefined) return undefined;
  const byPitch = PITCH_COLORS.map((_, pitch) =>
    sum(main.lines.filter((line) => line.key.pitch === pitch).map((line) => line.count)),
  );
  const equipment = zones
    .filter((zone) => EQUIPMENT_ZONES.includes(zone.label))
    .map((zone) => sum(zone.lines.map((line) => line.count)));
  return [...byPitch, sum(equipment)];
}

/** The colors of the deck's cards, `counts` as `barCounts` (none: no bar). */
export function PitchBar({ counts }: { counts: number[] | undefined }) {
  if (counts === undefined || counts.length === 0) return null;
  const parts = SECTIONS.map(({ name, color }, index) => ({
    name,
    color,
    count: counts[index] ?? 0,
  })).filter((part) => part.count > 0);
  const label = parts.map((part) => `${part.name}: ${part.count}`).join(", ");
  return (
    <div className={classes.pitchBar} role="img" aria-label={label} title={label}>
      {parts.map((part) => (
        <i key={part.name} style={{ flex: part.count, background: part.color }} />
      ))}
    </div>
  );
}
