import { ActionIcon, Alert, Button, Text } from "@mantine/core";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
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
import type { GridColumnOut, GridOut, GridRowOut, SharedSwapOut } from "../client/types.gen";
import { Face } from "../frame/Banner";
import { PITCH_COLORS } from "../frame/PitchBar";
import classes from "./MatchupGrid.module.css";
import { ShareDialog } from "./ShareDialog";
import { type Answer, SharedChoice } from "./SharedChoice";
import { planId, useGridEdits } from "./useGridEdits";
import { cardId, planRef } from "./usePlanEdits";
import { useShare } from "./useShare";

/** The main deck rows shown before "Show all": the changed ones, then a few more. */
const MAIN_ROWS = 8;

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
  /** The card the stepper was opened on, so it closes when its row is another card. */
  card: string;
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

/**
 * The cards against the matchups. Every cell is the change from the default; a cell opens a
 * stepper, and arrows, Home/End, `+` and `−` work from the keyboard (one cell is in the tab
 * order, the others are reached by arrows). A swap that other matchups share is marked, and
 * changing it asks whether it is meant here only or everywhere.
 */
export function MatchupGrid({ deckId }: { deckId: number }) {
  const [error, setError] = useState<unknown>(undefined);
  const grid = useQuery({
    ...matchupGridOptions({ path: { deck_id: deckId } }),
    placeholderData: keepPreviousData,
  });
  const { counts, setCopies } = useGridEdits(deckId, setError);
  const { mutateAsync: shareAgain } = useShare(deckId);
  const [all, setAll] = useState(false);
  // Main deck cards that had a change while this grid was open: a row stays after its change is
  // set back, and leaves on "Show fewer" or when the grid is opened again.
  const [kept, setKept] = useState<ReadonlySet<string>>(new Set());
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
  const view = useMemo(() => layout(data, all, kept), [data, all, kept]);
  useEffect(() => {
    const changed = (data?.rows ?? [])
      .filter((row) => row.main > 0 && changedAnywhere(row))
      .map((row) => cardId(row.card));
    setKept((now) =>
      changed.every((card) => now.has(card)) ? now : new Set([...now, ...changed]),
    );
  }, [data?.rows]);
  const { rows } = view;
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
    setOpen({ ...spot, card: cardId(found.card), answer });
    setActive(spot);
    const isShared = (found.shared[spot.col] ?? -1) >= 0;
    // At the default only "here only" exists, so a stored "everywhere" is not reused for it.
    if (isShared && (answer === null || next === found.start)) setChoice({ ...spot, next });
    else apply(spot, next, answer);
  }

  function openAt(spot: Spot) {
    const found = rows[spot.row];
    setActive(spot);
    setOpen((now) =>
      found === undefined || (now?.row === spot.row && now.col === spot.col)
        ? null
        : { ...spot, card: cardId(found.card), answer: null },
    );
  }

  // The rows change under an open stepper (a card back at its default leaves the list, "Show
  // all" adds rows): a stepper is closed when its row is no longer the card it was opened on.
  const openRow = open === null ? undefined : rows[open.row];
  useEffect(() => {
    if (open !== null && (openRow === undefined || cardId(openRow.card) !== open.card))
      setOpen(null);
  }, [open, openRow]);
  const latest = useRef(step);
  latest.current = step;
  const latestOpen = useRef(openAt);
  latestOpen.current = openAt;
  const onOpen = useCallback((spot: Spot) => latestOpen.current(spot), []);
  const onStep = useCallback((spot: Spot, delta: number) => latest.current(spot, delta), []);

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
        row: Math.min(rows.length - 1, Math.max(0, move.row)),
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
      <div className={classes.scroll}>
        <table className={classes.grid} aria-label="All matchups" onKeyDown={onKeyDown}>
          <thead>
            <tr>
              <th scope="col" className={classes.corner} />
              {data.columns.map((column, col) => (
                <th key={ids[col]} scope="col" className={classes.head}>
                  <Face hero={column.plan.hero} />
                  <span className={classes.headName} title={column.label}>
                    {column.label}
                  </span>
                  <span data-short={column.deck_size === data.deck_target ? undefined : "true"}>
                    {column.deck_size}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.groups.map((group) => (
              <Section key={group.title} title={group.title} span={data.columns.length + 1}>
                {group.rows.map((row) => {
                  const index = view.index.get(row) ?? 0;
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
            setOpen({ row: choice.row, col: choice.col, card: cardId(asked.card), answer });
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

interface Layout {
  groups: { title: string; rows: GridRowOut[] }[];
  index: Map<GridRowOut, number>;
  rows: GridRowOut[];
  hidden: number;
}

/** The sideboard rows, then the main deck rows that are shown, with the row numbers. */
function layout(data: GridOut | undefined, all: boolean, kept: ReadonlySet<string>): Layout {
  const side = (data?.rows ?? []).filter((row) => row.main === 0);
  const main = (data?.rows ?? []).filter((row) => row.main > 0);
  const short = main.filter(
    (row, place) => place < MAIN_ROWS || changedAnywhere(row) || kept.has(cardId(row.card)),
  );
  const shown = all ? main : short;
  const rows = [...side, ...shown];
  return {
    groups: [
      ...(side.length > 0 ? [{ title: "Sideboard", rows: side }] : []),
      { title: "Main deck", rows: shown },
    ],
    index: new Map(rows.map((row, place) => [row, place])),
    rows,
    hidden: main.length - short.length,
  };
}
