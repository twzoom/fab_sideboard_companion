import { Text } from "@mantine/core";
import type { CardCountOut, MatchupOut } from "../client/types.gen";
import { PITCH_COLORS } from "../frame/PitchBar";
import classes from "./Matchups.module.css";

function Lines({ cards, sign }: { cards: CardCountOut[]; sign: "+" | "−" }) {
  return cards.map(({ card, count }) => (
    <div key={`${card.name}|${card.pitch}`} className={classes.paperLine}>
      <b data-change={sign === "+" ? "in" : "out"}>
        {sign}
        {count}
      </b>
      <i
        className={classes.dot}
        style={{ background: PITCH_COLORS[card.pitch]?.color }}
        aria-hidden
      />
      {card.name}
    </div>
  ));
}

/** How the plan prints: its size, turn order, what comes in and out, the loadout, the note. */
export function MatchupPaper({ page }: { page: MatchupOut }) {
  const result = page.result;
  if (result === null) return null;
  const swaps = result.loadout.filter((row) => row.changed && row.line.key !== null);
  return (
    <>
      <Text size="sm" c="dimmed" mb="xs">
        How it prints
      </Text>
      <section className={classes.paperSheet} aria-label="Print preview">
        <div className={classes.paperTitle}>
          <b>{page.label}</b>
          <span>{result.match_deck_count} cards</span>
        </div>
        <div>{result.turn_order}</div>
        <div className={classes.paperGap}>
          <Lines cards={result.ins} sign="+" />
          {swaps.map((row) => (
            <div key={row.line.group + (row.line.key?.name ?? "")} className={classes.paperLine}>
              <b data-change="in">+1</b>
              {row.line.key?.name}
            </div>
          ))}
        </div>
        <div className={classes.paperGap}>
          <Lines cards={result.outs} sign="−" />
          {swaps.map(
            (row) =>
              row.replaced !== null && (
                <div key={`${row.line.group}|${row.replaced.name}`} className={classes.paperLine}>
                  <b data-change="out">−1</b>
                  {row.replaced.name}
                </div>
              ),
          )}
        </div>
        {page.note !== "" && <p className={classes.paperNote}>{page.note}</p>}
      </section>
    </>
  );
}
