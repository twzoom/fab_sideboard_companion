import { ActionIcon, Alert, Button, Text } from "@mantine/core";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  type KeyboardEvent,
  memo,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { errorMessage } from "../api";
import { matchupGridOptions } from "../client/@tanstack/react-query.gen";
import type {
  CardOut,
  GridColumnOut,
  GridOut,
  GridRowOut,
  GridSlotOut,
  SharedSwapOut,
} from "../client/types.gen";
import { Face } from "../frame/Banner";
import { PITCH_COLORS } from "../frame/PitchBar";
import { useScrollMemory } from "../frame/scrollMemory";
import { EquipmentRow } from "./GridEquipment";
import classes from "./MatchupGrid.module.css";
import { ShareDialog } from "./ShareDialog";
import { type Answer, SharedChoice } from "./SharedChoice";
import { planId, useGridEdits } from "./useGridEdits";
import { cardId, planRef } from "./usePlanEdits";
import { useShare } from "./useShare";

/** The main deck rows shown before "Show all": the changed ones, then a few more. */
const MAIN_ROWS = 8;

/**
 * The rows of a deck's grid that was left for one of its matchups. Coming back shows them again,
 * else the remembered scroll position would point at other rows.
 */
const left = new Map<number, { all: boolean; kept: ReadonlySet<string> }>();

const MORE = new Set(["+", "="]);
const LESS = new Set(["-", "−"]);

/** Move focus to a cell's button. */
function focusCell(spot: { row: number; col: number }) {
  document
    .querySelector<HTMLElement>(
      `td[data-row="${spot.row}"][data-col="${spot.col}"] button[data-cell]`,
    )
    ?.focus();
}

function sign(count: number): string {
  return count > 0 ? `+${count}` : `−${-count}`;
}

function changedAnywhere(row: GridRowOut): boolean {
  return row.now.some((now) => now !== row.start);
}

interface Spot {
  row: number;
  col: number;
}

interface Open extends Spot {
  /** What was answered for a shared swap while this stepper stays open. */
  answer: Answer | null;
  /** The key of the row it was opened on, so it closes when that row is another one. */
  key: string;
}

interface Choice extends Spot {
  next: number;
}

interface RowProps {
  row: GridRowOut;
  index: number;
  columns: GridColumnOut[];
  swaps: SharedSwapOut[];
  ids: string[];
  /** Counts asked for and not yet saved, by plan. */
  pending: Record<string, number> | undefined;
  /** The column of the one focusable cell of this row, -1 when it is in another row. */
  active: number;
  /** The column whose stepper is open, -1 for none. */
  open: number;
  onOpen: (spot: Spot) => void;
  onStep: (spot: Spot, delta: number) => void;
  onShare: (spot: Spot) => void;
}

const GridRow = memo(function GridRow(props: RowProps) {
  const { row, index, columns, swaps, ids, pending, active, open } = props;
  const color = PITCH_COLORS[row.card.pitch]?.color;
  return (
    <tr>
      <th scope="row" className={classes.card}>
        <div className={classes.cardInner}>
          <i className={classes.dot} style={{ background: color }} aria-hidden />
          <span className={classes.cardName}>{row.card.name}</span>
          <span className={classes.copies}>{row.main || row.side}</span>
        </div>
      </th>
      {columns.map((column, col) => {
        const count = pending?.[ids[col] ?? ""] ?? row.now[col] ?? 0;
        const delta = count - row.start;
        const swap = swaps[row.shared[col] ?? -1];
        const spot = { row: index, col };
        const label =
          `${row.card.name} against ${column.label}: ${count}` +
          (swap === undefined ? "" : `, shared with ${swap.heroes.join(", ")}`);
        return (
          <td
            key={ids[col]}
            data-row={index}
            data-col={col}
            data-change={delta === 0 ? undefined : delta > 0 ? "in" : "out"}
            data-shared={swap === undefined ? undefined : "true"}
          >
            <button
              type="button"
              className={classes.cell}
              data-cell
              tabIndex={active === col ? 0 : -1}
              aria-label={label}
              aria-expanded={open === col}
              title={swap === undefined ? undefined : `Shared with ${swap.heroes.join(", ")}`}
              onClick={() => props.onOpen(spot)}
            >
              {delta === 0 ? "" : sign(delta)}
              {swap !== undefined && <span className={classes.link} aria-hidden />}
            </button>
            {open === col && (
              <fieldset className={classes.stepper} aria-label={`${row.card.name} copies`}>
                <ActionIcon
                  variant="default"
                  size="sm"
                  aria-label={`Remove one ${row.card.name}`}
                  disabled={count <= row.floor}
                  onClick={() => props.onStep(spot, -1)}
                >
                  −
                </ActionIcon>
                <span className={classes.stepCount}>{count}</span>
                <ActionIcon
                  variant="default"
                  size="sm"
                  aria-label={`Add one ${row.card.name}`}
                  disabled={count >= row.most}
                  onClick={() => props.onStep(spot, 1)}
                >
                  +
                </ActionIcon>
                <Button
                  size="compact-xs"
                  variant="subtle"
                  disabled={delta === 0}
                  onClick={() => props.onShare(spot)}
                >
                  Use in more matchups
                </Button>
              </fieldset>
            )}
          </td>
        );
      })}
    </tr>
  );
});

interface HeadProps {
  deckId: number;
  column: GridColumnOut;
  target: number;
  /** Only the active cell's column is in the tab order, like the cells. */
  active: boolean;
  onLeave: () => void;
}

/** A column's head: the portrait and the name open the matchup. */
const Head = memo(function Head({ deckId, column, target, active, onLeave }: HeadProps) {
  return (
    <th scope="col" className={classes.head}>
      <Link
        to="/decks/$deckId/matchups"
        params={{ deckId: String(deckId) }}
        search={planRef(column.plan)}
        className={classes.headLink}
        tabIndex={active ? 0 : -1}
        onClick={onLeave}
      >
        <Face hero={column.plan.hero} />
        <span className={classes.headName} title={column.label}>
          {column.label}
        </span>
      </Link>
      <span data-short={column.deck_size === target ? undefined : "true"}>{column.deck_size}</span>
    </th>
  );
});

/**
 * The cards and the equipment against the matchups. A card cell is the change from the default
 * and opens a stepper; an equipment cell names what is worn instead of the default and opens a
 * picker. Arrows, Home/End, `+` and `−` work from the keyboard (one cell is in the tab order, the
 * others are reached by arrows). A swap that other matchups share is marked, and changing it asks
 * whether it is meant here only or everywhere.
 */
export function MatchupGrid({ deckId }: { deckId: number }) {
  const [error, setError] = useState<unknown>(undefined);
  const grid = useQuery({
    ...matchupGridOptions({ path: { deck_id: deckId } }),
    placeholderData: keepPreviousData,
  });
  const { counts, items, setCopies, setEquipment } = useGridEdits(deckId, setError);
  const { mutateAsync: shareAgain } = useShare(deckId);
  const [all, setAll] = useState(() => left.get(deckId)?.all ?? false);
  // Main deck cards that had a change while this grid was open: a row stays after its change is
  // set back, and leaves on "Show fewer" or when the grid is opened again, other than by coming
  // back from a matchup opened here.
  const [kept, setKept] = useState<ReadonlySet<string>>(
    () => left.get(deckId)?.kept ?? new Set<string>(),
  );
  useEffect(() => {
    left.delete(deckId);
  }, [deckId]);
  const [active, setActive] = useState<Spot>({ row: 0, col: 0 });
  const [open, setOpen] = useState<Open | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [sharing, setSharing] = useState<Spot | null>(null);
  // The cell to focus once a dialog is gone: the dialog unmounts, so it returns no focus.
  const [back, setBack] = useState<Spot | null>(null);
  useEffect(() => {
    if (back !== null && choice === null && sharing === null) {
      focusCell(back);
      setBack(null);
    }
  }, [back, choice, sharing]);

  const data = grid.data;
  const scroll = useScrollMemory<HTMLDivElement>(
    `${deckId}|all-matchups`,
    data !== undefined && data.columns.length > 0,
  );
  const view = useMemo(() => layout(data, all, kept), [data, all, kept]);
  useEffect(() => {
    const changed = (data?.rows ?? [])
      .filter((row) => row.main > 0 && changedAnywhere(row))
      .map((row) => cardId(row.card));
    setKept((now) =>
      changed.every((card) => now.has(card)) ? now : new Set([...now, ...changed]),
    );
  }, [data?.rows]);
  const { rows, keys } = view;
  const ids = useMemo(
    () => (data?.columns ?? []).map((c) => planId(planRef(c.plan))),
    [data?.columns],
  );

  function copies(spot: Spot): number {
    const found = rows[spot.row];
    if (found === undefined) return 0;
    return counts[cardId(found.card)]?.[ids[spot.col] ?? ""] ?? found.now[spot.col] ?? 0;
  }

  function apply(spot: Spot, next: number, answer: Answer | null) {
    const found = rows[spot.row];
    const column = data?.columns[spot.col];
    if (found === undefined || column === undefined) return;
    const swap = data?.swaps[found.shared[spot.col] ?? -1];
    if (answer === "everywhere" && swap !== undefined && next !== found.start) {
      shareAgain({ card: found.card, swap: swap.id, change: next - found.start }).then(
        () => setError(undefined),
        setError,
      );
    } else {
      setCopies(planRef(column.plan), found.card, next);
    }
  }

  function step(spot: Spot, delta: number) {
    const found = rows[spot.row];
    if (found === undefined) return;
    const now = copies(spot);
    const next = Math.min(found.most, Math.max(found.floor, now + delta));
    if (next === now) return;
    const same = open?.row === spot.row && open.col === spot.col;
    const answer = same ? open.answer : null;
    setOpen({ ...spot, key: cardId(found.card), answer });
    setActive(spot);
    const isShared = (found.shared[spot.col] ?? -1) >= 0;
    // At the default only "here only" exists, so a stored "everywhere" is not reused for it.
    if (isShared && (answer === null || next === found.start)) setChoice({ ...spot, next });
    else apply(spot, next, answer);
  }

  function openAt(spot: Spot) {
    const key = keys[spot.row];
    setActive(spot);
    // What a slot offers is known again once its last choice is saved.
    const saving = items[key ?? ""]?.[ids[spot.col] ?? ""] !== undefined;
    setOpen((now) =>
      key === undefined || saving || (now?.row === spot.row && now.col === spot.col)
        ? null
        : { ...spot, key, answer: null },
    );
  }

  function choose(spot: Spot, item: CardOut) {
    const worn = view.slots.get(spot.row)?.slot.worn[spot.col] ?? null;
    const column = data?.columns[spot.col];
    const key = keys[spot.row];
    focusCell(spot);
    setOpen(null);
    if (worn === null || column === undefined || key === undefined) return;
    if (item.name !== worn.name) setEquipment(planRef(column.plan), key, worn, item);
  }

  // The rows change under an open stepper (a card back at its default leaves the list, "Show
  // all" adds rows): a stepper is closed when its row is no longer the one it was opened on.
  const openKey = open === null ? undefined : keys[open.row];
  useEffect(() => {
    if (open !== null && openKey !== open.key) setOpen(null);
  }, [open, openKey]);
  const latest = useRef(step);
  latest.current = step;
  const latestOpen = useRef(openAt);
  latestOpen.current = openAt;
  const onOpen = useCallback((spot: Spot) => latestOpen.current(spot), []);
  const onStep = useCallback((spot: Spot, delta: number) => latest.current(spot, delta), []);
  const latestChoose = useRef(choose);
  latestChoose.current = choose;
  const onChoose = useCallback((spot: Spot, item: CardOut) => latestChoose.current(spot, item), []);
  const onClose = useCallback(() => setOpen(null), []);
  const onLeave = useCallback(() => {
    left.set(deckId, { all, kept });
  }, [deckId, all, kept]);

  function onKeyDown(event: KeyboardEvent<HTMLTableElement>) {
    const target = event.target as HTMLElement;
    const cell = target.closest<HTMLElement>("td[data-row]");
    if (cell === null) return;
    const spot = { row: Number(cell.dataset.row), col: Number(cell.dataset.col) };
    const columns = data?.columns.length ?? 0;
    const moves: Record<string, Spot> = {
      ArrowUp: { row: spot.row - 1, col: spot.col },
      ArrowDown: { row: spot.row + 1, col: spot.col },
      ArrowLeft: { row: spot.row, col: spot.col - 1 },
      ArrowRight: { row: spot.row, col: spot.col + 1 },
      Home: { row: spot.row, col: 0 },
      End: { row: spot.row, col: columns - 1 },
    };
    const move = moves[event.key];
    if (move !== undefined && target.matches("button[data-cell]")) {
      event.preventDefault();
      const to = {
        row: Math.min(keys.length - 1, Math.max(0, move.row)),
        col: Math.min(columns - 1, Math.max(0, move.col)),
      };
      setOpen(null);
      setActive(to);
      focusCell(to);
    } else if (event.key === "Escape" && open !== null) {
      event.preventDefault();
      setOpen(null);
      focusCell(spot);
    } else if (MORE.has(event.key) || LESS.has(event.key)) {
      event.preventDefault();
      step(spot, MORE.has(event.key) ? 1 : -1);
    }
  }

  if (grid.error !== null && data === undefined) {
    return (
      <Alert color="red" m="md" role="alert">
        {errorMessage(grid.error)}
      </Alert>
    );
  }
  if (data === undefined) return null;
  if (data.message !== null) {
    return (
      <Alert color="yellow" m="md">
        {data.message}
      </Alert>
    );
  }
  if (data.columns.length === 0) {
    return (
      <Text c="dimmed" m="md">
        No matchups yet. Add one from the list.
      </Text>
    );
  }
  const asked = choice === null ? undefined : rows[choice.row];
  const askedSwap =
    asked === undefined || choice === null ? undefined : data.swaps[asked.shared[choice.col] ?? -1];
  const shared = sharing === null ? undefined : rows[sharing.row];
  return (
    <div className={classes.frame}>
      {error !== undefined && (
        <Alert color="red" m="sm" role="alert" withCloseButton onClose={() => setError(undefined)}>
          {errorMessage(error)}
        </Alert>
      )}
      <div className={classes.scroll} {...scroll}>
        <table className={classes.grid} aria-label="All matchups" onKeyDown={onKeyDown}>
          <thead>
            <tr>
              <th scope="col" className={classes.corner} />
              {data.columns.map((column, col) => (
                <Head
                  key={ids[col]}
                  deckId={deckId}
                  column={column}
                  target={data.deck_target}
                  active={active.col === col}
                  onLeave={onLeave}
                />
              ))}
            </tr>
          </thead>
          <tbody>
            {view.groups.map((group) => (
              <Section key={group.title} title={group.title} span={data.columns.length + 1}>
                {group.rows.map((index) => {
                  const place = view.slots.get(index);
                  const row = rows[index];
                  if (place !== undefined) {
                    return (
                      <EquipmentRow
                        key={place.key}
                        slot={place.slot}
                        label={place.label}
                        index={index}
                        columns={data.columns}
                        ids={ids}
                        pending={items[place.key]}
                        active={active.row === index ? active.col : -1}
                        open={open?.row === index ? open.col : -1}
                        onOpen={onOpen}
                        onChoose={onChoose}
                        onClose={onClose}
                      />
                    );
                  }
                  if (row === undefined) return null;
                  return (
                    <GridRow
                      key={cardId(row.card)}
                      row={row}
                      index={index}
                      columns={data.columns}
                      swaps={data.swaps}
                      ids={ids}
                      pending={counts[cardId(row.card)]}
                      active={active.row === index ? active.col : -1}
                      open={open?.row === index ? open.col : -1}
                      onOpen={onOpen}
                      onStep={onStep}
                      onShare={setSharing}
                    />
                  );
                })}
              </Section>
            ))}
          </tbody>
        </table>
        {view.hidden > 0 && (
          <Button
            size="compact-sm"
            variant="subtle"
            m="sm"
            onClick={() => {
              if (all) setKept(new Set());
              setAll(!all);
            }}
          >
            {all ? "Show fewer main deck cards" : `Show all ${view.hidden} more main deck cards`}
          </Button>
        )}
      </div>
      {choice !== null && asked !== undefined && (
        <SharedChoice
          card={asked.card}
          heroes={askedSwap?.heroes ?? []}
          change={choice.next - asked.start}
          onAnswer={(answer) => {
            setOpen({ row: choice.row, col: choice.col, key: cardId(asked.card), answer });
            setChoice(null);
            setBack(choice);
            apply(choice, choice.next, answer);
          }}
          onClose={() => {
            setBack(choice);
            setChoice(null);
          }}
        />
      )}
      {sharing !== null && shared !== undefined && (
        <ShareDialog
          deckId={deckId}
          card={shared.card}
          change={copies(sharing) - shared.start}
          onClose={() => {
            setBack(sharing);
            setSharing(null);
          }}
        />
      )}
    </div>
  );
}

function Section({ title, span, children }: { title: string; span: number; children: ReactNode }) {
  return (
    <>
      <tr>
        <th scope="colgroup" colSpan={span} className={classes.section}>
          {title}
        </th>
      </tr>
      {children}
    </>
  );
}

/** A slot of the loadout as a row; the hands are numbered when there are two. */
interface SlotRow {
  key: string;
  label: string;
  slot: GridSlotOut;
}

interface Layout {
  /** The sections with the numbers of their rows. */
  groups: { title: string; rows: number[] }[];
  /** The card of each row; an equipment row has none. */
  rows: (GridRowOut | undefined)[];
  /** The equipment rows by row number. */
  slots: Map<number, SlotRow>;
  /** What each row is about, by row number. */
  keys: string[];
  hidden: number;
}

function slotRows(equipment: GridSlotOut[]): SlotRow[] {
  const seen = new Map<string, number>();
  return equipment.map((slot) => {
    const nth = (seen.get(slot.group) ?? 0) + 1;
    seen.set(slot.group, nth);
    const several = equipment.filter((other) => other.group === slot.group).length > 1;
    return {
      key: `slot|${slot.group}|${nth}`,
      label: several ? `${slot.group} ${nth}` : slot.group,
      slot,
    };
  });
}

/**
 * The sideboard rows, the equipment (above the main deck, so "Show all" never pushes it down)
 * and the main deck rows that are shown, numbered through.
 */
function layout(data: GridOut | undefined, all: boolean, kept: ReadonlySet<string>): Layout {
  const side = (data?.rows ?? []).filter((row) => row.main === 0);
  const main = (data?.rows ?? []).filter((row) => row.main > 0);
  const short = main.filter(
    (row, place) => place < MAIN_ROWS || changedAnywhere(row) || kept.has(cardId(row.card)),
  );
  const shown = all ? main : short;
  const equipment = slotRows(data?.equipment ?? []);
  const numbers = (from: number, count: number) =>
    Array.from({ length: count }, (_, n) => from + n);
  const worn = numbers(side.length, equipment.length);
  return {
    groups: [
      ...(side.length > 0 ? [{ title: "Sideboard", rows: numbers(0, side.length) }] : []),
      ...(worn.length > 0 ? [{ title: "Equipment", rows: worn }] : []),
      { title: "Main deck", rows: numbers(side.length + worn.length, shown.length) },
    ],
    rows: [...side, ...equipment.map(() => undefined), ...shown],
    slots: new Map(equipment.map((found, n) => [side.length + n, found])),
    keys: [
      ...side.map((row) => cardId(row.card)),
      ...equipment.map((found) => found.key),
      ...shown.map((row) => cardId(row.card)),
    ],
    hidden: main.length - short.length,
  };
}
