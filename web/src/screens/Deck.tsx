import { Alert, Badge, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { deckOptions } from "../client/@tanstack/react-query.gen";
import type { DeckOut, FlagOut, ZoneOut } from "../client/types.gen";
import { Icon } from "../frame/Icon";
import { PITCH_COLORS } from "../frame/PitchBar";
import classes from "./Deck.module.css";

/** The zones that list the cards, as against the equipment beside them. */
const CARD_ZONES = new Set(["Main", "Sideboard"]);

const PICK_TEXT = {
  open: "The main-deck equipment is more than the slots hold: the default loadout still needs a pick.",
  stale: "The saved default loadout no longer applies: it needs a new pick.",
};

const FLAG_COLORS = { error: "red", warning: "yellow", info: "blue" } as const;

/** A deck's counts, cards and equipment, as saved (read only). */
export function Deck() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  const { data: deck } = useQuery(deckOptions({ path: { deck_id: Number(deckId) } }));
  // The frame shows an unreadable deck's problem and has no page for it.
  if (deck === undefined || deck.problem !== null) return null;
  const cards = deck.zones.filter((zone) => CARD_ZONES.has(zone.label));
  const rest = deck.zones.filter((zone) => !CARD_ZONES.has(zone.label));
  return (
    <>
      <Metrics deck={deck} />
      <div className={classes.columns}>
        <div className={classes.cards}>
          {cards.map((zone) => (
            <Zone key={zone.label} zone={zone} />
          ))}
        </div>
        <aside className={classes.aside} aria-label="Equipment and checks">
          {deck.loadout_pick !== null && (
            <Alert color="yellow" mb="md">
              {PICK_TEXT[deck.loadout_pick]}
            </Alert>
          )}
          {rest.map((zone) => (
            <Zone key={zone.label} zone={zone} />
          ))}
          <Flags flags={deck.flags} />
        </aside>
      </div>
    </>
  );
}

function Metrics({ deck }: { deck: DeckOut }) {
  return (
    <div className={classes.metrics}>
      {deck.metrics.map((metric) => (
        <div key={metric.label}>
          <Text size="sm" c="dimmed">
            {metric.label}
          </Text>
          <Title order={2} size={26}>
            {metric.value}
          </Title>
          {metric.caption !== "" && (
            <Text size="xs" c="dimmed">
              {metric.caption}
            </Text>
          )}
        </div>
      ))}
    </div>
  );
}

function Zone({ zone }: { zone: ZoneOut }) {
  return (
    <section aria-label={zone.label}>
      <Title order={3} size="sm" className={classes.zoneTitle}>
        {zone.label}
        <span>{zone.total}</span>
      </Title>
      {zone.lines.map((line) => (
        <div key={`${line.key.name}|${line.key.pitch}`} className={classes.line}>
          <span className={classes.count}>{line.count}</span>
          {line.icon !== "" ? (
            <Icon name={line.icon} />
          ) : (
            <i
              className={classes.pitch}
              style={{ background: PITCH_COLORS[line.key.pitch]?.color }}
              aria-hidden
            />
          )}
          <span>{line.key.name}</span>
        </div>
      ))}
    </section>
  );
}

function Flags({ flags }: { flags: FlagOut[] }) {
  if (flags.length === 0) return null;
  return (
    <section aria-label="Checks">
      <Title order={3} size="sm" className={classes.zoneTitle}>
        Checks
      </Title>
      {flags.map((flag) => (
        <Text key={flag.fingerprint} size="sm" mb={6}>
          <Badge color={FLAG_COLORS[flag.level]} variant="light" mr={8}>
            {flag.level}
          </Badge>
          {flag.message}
        </Text>
      ))}
    </section>
  );
}
