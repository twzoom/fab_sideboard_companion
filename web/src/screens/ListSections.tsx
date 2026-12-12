import { Button } from "@mantine/core";
import { type ReactNode, useId, useState } from "react";
import type { ArchivedRowOut, CoveredHeroOut, UnreleasedOut } from "../client/types.gen";
import { Face } from "../frame/Banner";
import classes from "./Matchups.module.css";

/**
 * A titled part of the list that opens and closes (not kept between visits). `action` sits
 * beside the title, outside the toggle.
 */
export function Section({
  title,
  count,
  open = false,
  searching = false,
  action,
  children,
}: {
  title: string;
  count: number;
  open?: boolean;
  /** A search is on: the section shows its matches whether or not it was opened. */
  searching?: boolean;
  action?: ReactNode;
  children: ReactNode;
}) {
  const [opened, setOpened] = useState(open);
  const shown = opened || searching;
  const id = useId();
  return (
    <section>
      <div className={classes.sectionTitle}>
        <button
          type="button"
          className={classes.toggle}
          aria-expanded={shown}
          aria-controls={id}
          onClick={() => setOpened(!shown)}
        >
          <span aria-hidden>{shown ? "▾" : "▸"}</span>
          <span>{`${title} (${count})`}</span>
        </button>
        {action}
      </div>
      <div id={id} hidden={!shown}>
        {children}
      </div>
    </section>
  );
}

/** Heroes a class or tag matchup covers: which target covers them, and a way to give them their own. */
export function CoveredRows({
  heroes,
  busy,
  onCreate,
}: {
  heroes: CoveredHeroOut[];
  busy: boolean;
  onCreate: (hero: string) => void;
}) {
  return (
    <ul className={classes.rows}>
      {heroes.map((hero) => (
        <li key={hero.hero} className={classes.line}>
          <Face hero={hero.hero} />
          <span className={classes.heroText}>
            <span>{hero.label}</span>
            <small>{`Covered by ${hero.by}`}</small>
          </span>
          <Button
            size="compact-xs"
            variant="subtle"
            disabled={busy}
            onClick={() => onCreate(hero.hero)}
          >
            Create matchup
          </Button>
        </li>
      ))}
    </ul>
  );
}

/** Heroes that are not released yet, with the date, that can still get a plan. */
export function UnreleasedRows({
  heroes,
  busy,
  onCreate,
  onAddPlan,
}: {
  heroes: UnreleasedOut[];
  busy: boolean;
  onCreate: (hero: string) => void;
  onAddPlan: (hero: string) => void;
}) {
  return (
    <ul className={classes.rows}>
      {heroes.map((hero) => (
        <li key={hero.hero} className={classes.line}>
          <Face hero={hero.hero} />
          <span className={classes.heroText}>
            <span>{hero.label}</span>
            <small>{hero.release_date === null ? "Unreleased" : `Out ${hero.release_date}`}</small>
          </span>
          <Button
            size="compact-xs"
            variant="subtle"
            disabled={busy}
            onClick={() => onCreate(hero.hero)}
          >
            Create
          </Button>
          <Button size="compact-xs" variant="subtle" onClick={() => onAddPlan(hero.hero)}>
            Add plan…
          </Button>
        </li>
      ))}
    </ul>
  );
}

/** Archived plans: open one (read-only) or delete it. */
export function ArchivedRows({
  rows,
  onOpen,
  onDelete,
}: {
  rows: ArchivedRowOut[];
  onOpen: (row: ArchivedRowOut) => void;
  onDelete: (row: ArchivedRowOut) => void;
}) {
  return (
    <ul className={classes.rows}>
      {rows.map((row) => (
        <li key={`${row.plan.hero}|${row.plan.kind}|${row.plan.name}`} className={classes.line}>
          <span className={classes.heroText}>
            <span>{row.label}</span>
            <small>{row.reason}</small>
          </span>
          <Button
            size="compact-xs"
            variant="subtle"
            onClick={() => onOpen(row)}
            aria-label={`Open ${row.label}`}
          >
            Open
          </Button>
          <Button
            size="compact-xs"
            variant="subtle"
            color="red"
            onClick={() => onDelete(row)}
            aria-label={`Delete ${row.label}`}
          >
            Delete
          </Button>
        </li>
      ))}
    </ul>
  );
}
