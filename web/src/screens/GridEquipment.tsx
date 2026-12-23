import { type KeyboardEvent, memo, useEffect, useRef } from "react";
import type { CardOut, GridColumnOut, GridSlotOut } from "../client/types.gen";
import classes from "./MatchupGrid.module.css";

interface Spot {
  row: number;
  col: number;
}

interface Props {
  slot: GridSlotOut;
  /** The slot's name; the hands are numbered when there are two. */
  label: string;
  index: number;
  columns: GridColumnOut[];
  ids: string[];
  /** Items asked for and not yet saved, by plan. */
  pending: Record<string, CardOut> | undefined;
  /** The column of the one focusable cell of this row, -1 when it is in another row. */
  active: number;
  /** The column whose picker is open, -1 for none. */
  open: number;
  onOpen: (spot: Spot) => void;
  onChoose: (spot: Spot, item: CardOut) => void;
  onClose: () => void;
}

/**
 * One slot of the loadout: a cell is empty at the default, else it names the worn item. A cell
 * whose matchup wears nothing there has no picker: an empty slot can't be filled here.
 */
export const EquipmentRow = memo(function EquipmentRow(props: Props) {
  const { slot, label, index, columns, ids, pending, active, open } = props;
  const start = slot.default?.name;
  return (
    <tr>
      <th scope="row" className={classes.card}>
        <div className={classes.slotInner}>
          <span className={classes.slotGroup}>{slot.group}</span>
          <span className={classes.cardName} title={start}>
            {start ?? "Empty"}
          </span>
        </div>
      </th>
      {columns.map((column, col) => {
        const waiting = pending?.[ids[col] ?? ""];
        const worn = waiting ?? slot.worn[col] ?? null;
        const name = worn?.name ?? "Empty";
        const changed = worn?.name !== start;
        const spot = { row: index, col };
        return (
          <td
            key={ids[col]}
            data-row={index}
            data-col={col}
            data-change={changed ? "swap" : undefined}
          >
            <button
              type="button"
              className={`${classes.cell} ${classes.item}`}
              data-cell
              tabIndex={active === col ? 0 : -1}
              aria-label={`${label} against ${column.label}: ${name}`}
              aria-haspopup={worn === null ? undefined : "menu"}
              aria-expanded={open === col}
              aria-busy={waiting !== undefined}
              title={worn === null ? "Nothing worn here" : changed ? name : undefined}
              onClick={() => props.onOpen(spot)}
            >
              {changed && <span className={classes.itemName}>{name}</span>}
            </button>
            {open === col && worn !== null && (
              <Picker
                title={`${slot.group} against ${column.label}`}
                worn={worn}
                start={slot.default}
                options={slot.options[col] ?? []}
                // The last columns have no room to the right.
                end={col >= 2 && col >= columns.length - 2}
                onChoose={(item) => props.onChoose(spot, item)}
                onClose={props.onClose}
              />
            )}
          </td>
        );
      })}
    </tr>
  );
});

interface PickerProps {
  title: string;
  worn: CardOut;
  start: CardOut | null;
  options: CardOut[];
  end: boolean;
  onChoose: (item: CardOut) => void;
  onClose: () => void;
}

/** The items a slot can wear, the default first. Escape is the grid's to handle. */
function Picker({ title, worn, start, options, end, onChoose, onClose }: PickerProps) {
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    menu.current?.querySelector<HTMLElement>('[aria-checked="true"]')?.focus();
  }, []);
  const sorted = [worn, ...options].toSorted(
    (a, b) =>
      Number(b.name === start?.name) - Number(a.name === start?.name) ||
      a.name.localeCompare(b.name),
  );

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const found = [...event.currentTarget.querySelectorAll<HTMLElement>("button")];
    const at = found.indexOf(event.target as HTMLElement);
    const moves: Record<string, number> = {
      ArrowUp: Math.max(0, at - 1),
      ArrowDown: Math.min(found.length - 1, at + 1),
      Home: 0,
      End: found.length - 1,
    };
    const to = moves[event.key];
    if (to === undefined) return;
    event.preventDefault();
    found[to]?.focus();
  }

  return (
    <div
      ref={menu}
      role="menu"
      tabIndex={-1}
      aria-label={title}
      className={classes.picker}
      data-end={end ? "true" : undefined}
      onKeyDown={onKeyDown}
      onBlur={(event) => {
        // The cell's own button toggles the picker, so moving there doesn't close it first.
        const cell = event.currentTarget.closest("td");
        if (!cell?.contains(event.relatedTarget)) onClose();
      }}
    >
      <div className={classes.pickerTitle}>{title}</div>
      {sorted.map((item) => (
        <button
          key={item.name}
          type="button"
          role="menuitemradio"
          aria-checked={item.name === worn.name}
          tabIndex={-1}
          className={classes.option}
          onClick={() => onChoose(item)}
        >
          <span className={classes.check} aria-hidden>
            {item.name === worn.name ? "✓" : ""}
          </span>
          {item.name}
          {item.name === start?.name && <span className={classes.isDefault}>Default</span>}
        </button>
      ))}
      {options.length === 0 && (
        <div className={classes.pickerTitle}>The deck has no other item for this slot.</div>
      )}
    </div>
  );
}
