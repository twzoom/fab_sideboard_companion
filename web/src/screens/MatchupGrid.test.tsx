import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import type {
  CardOut,
  GridOut,
  GridRowOut,
  GridSlotOut,
  PlanOut,
  SharedSwapOut,
} from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";
import { sharedSwap } from "../testing/matchups";
import { forgetGridPlace } from "./gridPlace";

// Every render of a grid row reads the color of its card's pitch: count those reads.
const reads = vi.hoisted(() => ({ count: 0 }));
vi.mock("../frame/PitchBar", async (original) => {
  const found = await original<typeof import("../frame/PitchBar")>();
  return {
    ...found,
    PITCH_COLORS: new Proxy(found.PITCH_COLORS, {
      get(target, key, receiver) {
        reads.count += 1;
        return Reflect.get(target, key, receiver);
      },
    }),
  };
});

beforeEach(() => forgetGridPlace(1));

const plan = (hero: string): PlanOut => ({ hero, kind: "plain", name: "" });

const HEROES = ["Dorinthea", "Fang", "Ira"];

function row(name: string, extra: Partial<GridRowOut> = {}, columns = HEROES.length): GridRowOut {
  return {
    card: { name, pitch: 1 },
    main: 3,
    side: 0,
    start: 3,
    floor: 0,
    most: 3,
    now: Array<number>(columns).fill(3),
    shared: Array<number>(columns).fill(-1),
    ...extra,
  };
}

function grid(extra: Partial<GridOut> = {}): GridOut {
  return {
    columns: HEROES.map((hero) => ({ plan: plan(hero), label: hero, deck_size: 60 })),
    rows: [
      row("Side card", { main: 0, side: 2, start: 0, most: 2, now: [0, 1, 0] }),
      row("Red card", { now: [3, 3, 2] }),
      row("Blue card"),
    ],
    equipment: [],
    swaps: [],
    groups: [
      { name: "warrior", kind: "class or talent", plans: [plan("Dorinthea"), plan("Fang")] },
    ],
    message: null,
    deck_target: 60,
    ...extra,
  };
}

const item = (name: string): CardOut => ({ name, pitch: 0 });

function slot(group: string, start: string, options: string[], worn: string[] = []): GridSlotOut {
  const now = HEROES.map((_, col) => worn[col] || start);
  return {
    group,
    default: item(start),
    worn: now.map(item),
    options: now.map((name) => [start, ...options].filter((o) => o !== name).map(item)),
  };
}

const LONG = "Blood Splattered Vest of the Endless Winter Night";

/** Two equal weapons, a changed head and a chest with a long-named spare. */
function geared(): GridOut {
  return grid({
    equipment: [
      slot("Hands", "Knife", ["Axe"]),
      slot("Hands", "Knife", ["Axe"]),
      slot("Head", "Mask", ["Hood", "Crown"], ["", "Hood", ""]),
      slot("Chest", "Tunic", [LONG]),
    ],
  });
}

const json = (body: unknown, status = 200) => Response.json(body, { status });

/** The grid API: the grid it answers with and every call sent to the edit routes. */
function api(start: GridOut = grid(), extra: Record<string, unknown> = {}) {
  const seen: { path: string; body: unknown }[] = [];
  const state = { grid: start, fetched: 0 };
  const record = (path: string, answer: (body: unknown) => unknown) => async (request: Request) => {
    seen.push({ path, body: await request.clone().json() });
    return answer(seen.at(-1)?.body);
  };
  const answers = {
    ...ANSWERS,
    "/api/decks/1/matchups": {
      rows: [],
      not_started: [],
      unreleased: [],
      message: null,
      suggested: [],
      archived: [],
      archive_notices: [],
      restore_notices: [],
      covered: [],
      archive_suggestions: [],
      deck_target: 60,
    },
    "/api/decks/1/matchups/grid": () => {
      state.fetched += 1;
      return state.grid;
    },
    "/api/decks/1/matchup/copies": record("copies", async (body) => {
      await new Promise((resolve) => setTimeout(resolve, 30));
      const { plan: who, card, count } = body as { plan: PlanOut; card: string; count: number };
      const col = state.grid.columns.findIndex((c) => c.plan.hero === who.hero);
      const found = state.grid.rows.find((r) => r.card.name === card);
      if (found !== undefined) found.now[col] = count;
      return {};
    }),
    "/api/decks/1/matchup/equipment": record("equipment", (body) => {
      const {
        plan: who,
        worn,
        replacement,
      } = body as {
        plan: PlanOut;
        worn: string;
        replacement: string;
      };
      const col = state.grid.columns.findIndex((c) => c.plan.hero === who.hero);
      const slot = state.grid.equipment.find((s) => s.worn[col]?.name === worn);
      if (slot !== undefined) {
        slot.worn[col] = item(replacement);
        slot.options[col] = (slot.options[col] ?? [])
          .filter((option) => option.name !== replacement)
          .concat(item(worn));
      }
      return {};
    }),
    ...extra,
  };
  return { seen, state, answers, record };
}

function cell(card: string, hero: string): HTMLElement {
  return screen.getByRole("button", { name: new RegExp(`^${card} against ${hero}:`) });
}

const PATH = "/decks/1/matchups/all";

test("shows each plan's change and names the shared ones", async () => {
  const shared = grid({
    swaps: [
      {
        id: "s1",
        card: { name: "Red card", pitch: 1 },
        change: -1,
        heroes: ["Ira"],
        plans: [plan("Ira")],
      },
    ],
    rows: [row("Red card", { now: [3, 3, 2], shared: [-1, -1, 0] })],
  });
  openApp(PATH, api(shared).answers);
  const found = await screen.findByRole("button", {
    name: "Red card against Ira: 2, shared with Ira",
  });
  expect(found).toHaveTextContent("−1");
  expect(cell("Red card", "Fang")).toHaveTextContent("");
  expect(screen.getByRole("columnheader", { name: /Dorinthea/ })).toBeVisible();
  expect(screen.getByText("Main deck")).toBeVisible();
});

test("a cell opens a stepper that edits one plan's copies", async () => {
  const { answers, seen } = api();
  openApp(PATH, answers);
  await userEvent.click(await screen.findByRole("button", { name: /^Red card against Fang/ }));
  const stepper = screen.getByRole("group", { name: "Red card copies" });
  await userEvent.click(within(stepper).getByRole("button", { name: "Remove one Red card" }));
  expect(await screen.findByRole("button", { name: /^Red card against Fang: 2/ })).toBeVisible();
  expect(seen).toEqual([
    {
      path: "copies",
      body: { plan: plan("Fang"), card: "Red card", pitch: 1, count: 2 },
    },
  ]);
});

test("the stepper stops at the card's limits", async () => {
  openApp(PATH, api().answers);
  await userEvent.click(await screen.findByRole("button", { name: /^Red card against Fang/ }));
  const stepper = screen.getByRole("group", { name: "Red card copies" });
  expect(within(stepper).getByRole("button", { name: "Add one Red card" })).toBeDisabled();
});

test("arrows move between cells, plus and minus change the count, Escape closes", async () => {
  const { answers, seen } = api();
  openApp(PATH, answers);
  const first = await screen.findByRole("button", { name: /^Side card against Dorinthea/ });
  first.focus();
  await userEvent.keyboard("{ArrowRight}");
  expect(cell("Side card", "Fang")).toHaveFocus();
  await userEvent.keyboard("{ArrowDown}");
  expect(cell("Red card", "Fang")).toHaveFocus();
  await userEvent.keyboard("{End}");
  expect(cell("Red card", "Ira")).toHaveFocus();
  await userEvent.keyboard("{Home}");
  expect(cell("Red card", "Dorinthea")).toHaveFocus();
  await userEvent.keyboard("-");
  expect(await screen.findByRole("group", { name: "Red card copies" })).toBeVisible();
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]?.body).toMatchObject({ card: "Red card", count: 2 });
  await userEvent.keyboard("−");
  await waitFor(() => expect(seen).toHaveLength(2));
  expect(seen[1]?.body).toMatchObject({ count: 1 });
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("group", { name: "Red card copies" })).toBeNull();
  expect(cell("Red card", "Dorinthea")).toHaveFocus();
});

test("only one cell is in the tab order", async () => {
  openApp(PATH, api().answers);
  await screen.findByRole("table", { name: "All matchups" });
  const cells = screen.getAllByRole("button", { name: / against / });
  expect(cells.filter((found) => found.tabIndex === 0)).toHaveLength(1);
});

function sharedGrid(): GridOut {
  return grid({
    swaps: [
      {
        id: "01968a2e-4c1d-7a3b-9f00-0123456789aa",
        card: { name: "Red card", pitch: 1 },
        change: -1,
        heroes: ["Ira", "Fang"],
        plans: [plan("Ira"), plan("Fang")],
      },
    ],
    rows: [row("Red card", { now: [3, 2, 2], shared: [-1, 0, 0] })],
  });
}

test("changing a shared cell asks once, and here only is a direct edit", async () => {
  const { answers, seen } = api(sharedGrid());
  openApp(PATH, answers);
  (await screen.findByRole("button", { name: /^Red card against Fang/ })).focus();
  await userEvent.keyboard("+");
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/shared with Ira, Fang/)).toBeVisible();
  await userEvent.click(within(dialog).getByRole("button", { name: "Here only" }));
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]).toMatchObject({ path: "copies", body: { plan: plan("Fang"), count: 3 } });
  // The stepper is still open: the next press does not ask again.
  await waitFor(() => expect(cell("Red card", "Fang")).toHaveFocus());
  await userEvent.keyboard("-");
  await waitFor(() => expect(seen).toHaveLength(2));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("everywhere shares the swap again with the new count", async () => {
  const { answers, seen, record } = api(sharedGrid());
  openApp(PATH, {
    ...answers,
    "/api/decks/1/shared-swaps": record("share", () => sharedGrid()),
  });
  (await screen.findByRole("button", { name: /^Red card against Fang/ })).focus();
  await userEvent.keyboard("-");
  await userEvent.click(await screen.findByRole("button", { name: "Everywhere" }));
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]).toEqual({
    path: "share",
    body: {
      card: "Red card",
      pitch: 1,
      change: -2,
      plans: [],
      again: "01968a2e-4c1d-7a3b-9f00-0123456789aa",
    },
  });
});

test("going back to the default can only be done here", async () => {
  openApp(PATH, api(sharedGrid()).answers);
  (await screen.findByRole("button", { name: /^Red card against Fang/ })).focus();
  await userEvent.keyboard("+");
  expect(await screen.findByRole("button", { name: "Everywhere" })).toBeDisabled();
});

test("a swap is used in more matchups: chosen by name or by group", async () => {
  const { answers, seen, record } = api();
  openApp(PATH, {
    ...answers,
    "/api/decks/1/shared-swaps": record("share", () => grid()),
  });
  await userEvent.click(await screen.findByRole("button", { name: /^Red card against Ira/ }));
  await userEvent.click(screen.getByRole("button", { name: "Use in more matchups" }));
  const dialog = await screen.findByRole("dialog");
  // The matchups that already make this swap are ticked.
  expect(within(dialog).getByRole("checkbox", { name: "Ira" })).toBeChecked();
  expect(within(dialog).getByRole("checkbox", { name: "Fang" })).not.toBeChecked();
  expect(dialog.textContent).not.toMatch(/rule/i);
  await userEvent.click(within(dialog).getByRole("button", { name: "warrior" }));
  expect(within(dialog).getByRole("checkbox", { name: "Fang" })).toBeChecked();
  expect(within(dialog).getByRole("checkbox", { name: "Dorinthea" })).toBeChecked();
  await userEvent.click(within(dialog).getByRole("button", { name: "Use in these matchups" }));
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]?.body).toEqual({
    card: "Red card",
    pitch: 1,
    change: -1,
    plans: [plan("Dorinthea"), plan("Fang"), plan("Ira")],
    again: null,
  });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

test("a refused share says why and keeps the dialog", async () => {
  const { answers, record } = api();
  openApp(PATH, {
    ...answers,
    "/api/decks/1/shared-swaps": record("share", () =>
      json({ error: { code: "refused", message: "A core card can't be cut." } }, 422),
    ),
  });
  await userEvent.click(await screen.findByRole("button", { name: /^Red card against Ira/ }));
  await userEvent.click(screen.getByRole("button", { name: "Use in more matchups" }));
  await userEvent.click(await screen.findByRole("button", { name: "Use in these matchups" }));
  expect(await screen.findByText("A core card can't be cut.")).toBeVisible();
  expect(screen.getByRole("dialog")).toBeVisible();
});

test("a failed edit says why and shows the server's count again", async () => {
  const { answers, record } = api();
  openApp(PATH, {
    ...answers,
    "/api/decks/1/matchup/copies": record("copies", () =>
      json({ error: { code: "refused", message: "Not that many." } }, 422),
    ),
  });
  (await screen.findByRole("button", { name: /^Red card against Fang/ })).focus();
  await userEvent.keyboard("-");
  expect(await screen.findByText("Not that many.")).toBeVisible();
  expect(await screen.findByRole("button", { name: /^Red card against Fang: 3/ })).toBeVisible();
});

test("a deck whose loadout needs a pick shows the message", async () => {
  const message = grid({ columns: [], rows: [], groups: [], message: "Pick the loadout first." });
  openApp(PATH, api(message).answers);
  expect(await screen.findByText("Pick the loadout first.")).toBeVisible();
});

test("the toggle switches between one matchup and all of them", async () => {
  const { answers } = api();
  const { history } = openApp("/decks/1/matchups", answers);
  await userEvent.click(await screen.findByText("All matchups"));
  expect(await screen.findByRole("table", { name: "All matchups" })).toBeVisible();
  expect(history.location.pathname).toBe(PATH);
  await userEvent.click(screen.getByText("One matchup"));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
});

const MANY = 60;
const CARDS = 24;

function big(): GridOut {
  const columns = Array.from({ length: MANY }, (_, n) => ({
    plan: plan(`Hero ${n}`),
    label: `Hero ${n}`,
    deck_size: 60,
  }));
  return grid({
    columns,
    groups: [],
    rows: Array.from({ length: CARDS }, (_, n) =>
      row(`Card ${n}`, { main: 3, now: Array<number>(MANY).fill(3) }, MANY),
    ),
  });
}

test("60 matchups: quick presses edit in order and fetch the grid once more", async () => {
  const { answers, seen, state } = api(big());
  // The first save is held until all presses are in: how long a press takes on a loaded
  // machine must not decide whether the presses queue behind it.
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const save = answers["/api/decks/1/matchup/copies"] as (request: Request) => Promise<unknown>;
  openApp(PATH, {
    ...answers,
    "/api/decks/1/matchup/copies": async (request: Request) => {
      await gate;
      return save(request);
    },
  });
  const start = await screen.findByRole("button", { name: /^Card 0 against Hero 0:/ });
  expect(screen.getAllByRole("button", { name: / against / })).toHaveLength(MANY * 8);
  start.focus();
  await userEvent.keyboard("-");
  await userEvent.keyboard("-");
  await userEvent.keyboard("-");
  release();
  await waitFor(() => expect(seen).toHaveLength(3));
  expect(seen.map((call) => (call.body as { count: number }).count)).toEqual([2, 1, 0]);
  await waitFor(() => expect(state.fetched).toBe(2));
});

test("an edit keeps its count until the grid shows it, and the next press goes on from it", async () => {
  const { answers, seen, state } = api(big());
  const fetch = answers["/api/decks/1/matchups/grid"] as () => GridOut;
  openApp(PATH, {
    ...answers,
    "/api/decks/1/matchups/grid": async () => {
      const found = fetch();
      if (state.fetched > 1) await new Promise((resolve) => setTimeout(resolve, 300));
      return found;
    },
  });
  (await screen.findByRole("button", { name: /^Card 0 against Hero 0:/ })).focus();
  await userEvent.keyboard("-");
  await waitFor(() => expect(seen).toHaveLength(1));
  // The edit is saved and the grid is on its way: the cell must not snap back to 3.
  expect(screen.getByRole("button", { name: /^Card 0 against Hero 0: 2/ })).toBeVisible();
  await userEvent.keyboard("-");
  await waitFor(() => expect(seen).toHaveLength(2));
  expect(seen[1]?.body).toMatchObject({ count: 1 });
});

test("one edit renders one row of the grid", async () => {
  const { answers, seen, state } = api(big());
  openApp(PATH, answers);
  (await screen.findByRole("button", { name: /^Card 0 against Hero 0:/ })).focus();
  const before = reads.count;
  await userEvent.keyboard("-");
  await waitFor(() => expect(seen).toHaveLength(1));
  await waitFor(() => expect(state.fetched).toBe(2));
  await screen.findByRole("button", { name: /^Card 0 against Hero 0: 2/ });
  // 8 rows are shown: all of them rendering again would read the colors 8 times or more.
  expect(reads.count - before).toBeLessThan(8);
});

test("going back to the default of a shared cell asks again, even after everywhere", async () => {
  const { answers, record } = api(sharedGrid());
  openApp(PATH, {
    ...answers,
    "/api/decks/1/shared-swaps": record("share", () => sharedGrid()),
  });
  (await screen.findByRole("button", { name: /^Red card against Fang/ })).focus();
  await userEvent.keyboard("-");
  await userEvent.click(await screen.findByRole("button", { name: "Everywhere" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(cell("Red card", "Fang")).toHaveFocus());
  await userEvent.keyboard("{+}{+}");
  expect(await screen.findByRole("button", { name: "Everywhere" })).toBeDisabled();
});

test("Show all main deck cards can be undone with Show fewer", async () => {
  const many = Array.from({ length: 12 }, (_, at) => row(`Card ${at}`));
  const { answers } = api(grid({ rows: many }));
  openApp(PATH, answers);
  await userEvent.click(
    await screen.findByRole("button", { name: "Show all 4 more main deck cards" }),
  );
  expect(screen.getByText("Card 11")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Show fewer main deck cards" }));
  expect(screen.queryByText("Card 11")).toBeNull();
  expect(screen.getByRole("button", { name: "Show all 4 more main deck cards" })).toBeVisible();
});

test("a row set back to its default stays until Show fewer", async () => {
  const many = Array.from({ length: 12 }, (_, at) =>
    row(`Card ${at}`, at === 10 ? { now: [2, 3, 3] } : {}),
  );
  const { answers } = api(grid({ rows: many }));
  openApp(PATH, answers);
  // Changed in one matchup, so it shows without "Show all".
  (await screen.findByRole("button", { name: /^Card 10 against Dorinthea/ })).focus();
  await userEvent.keyboard("+");
  await waitFor(() =>
    expect(screen.getByRole("button", { name: /^Card 10 against Dorinthea: 3/ })).toBeVisible(),
  );
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(screen.getByText("Card 10")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Show all 3 more main deck cards" }));
  await userEvent.click(screen.getByRole("button", { name: "Show fewer main deck cards" }));
  expect(screen.queryByText("Card 10")).toBeNull();
});

test("a column header keeps the full name as its tooltip", async () => {
  openApp(PATH, api().answers);
  const header = await screen.findByRole("columnheader", { name: /Dorinthea/ });
  expect(within(header).getByTitle("Dorinthea")).toBeVisible();
});

test("a column's portrait and name open its matchup, a variant's too", async () => {
  const variant: PlanOut = { hero: "Fang", kind: "custom", name: "Fatigue" };
  const start = grid();
  start.columns[1] = { plan: variant, label: "Fang (Fatigue)", deck_size: 60 };
  const { history } = openApp(PATH, api(start).answers);
  await userEvent.click(await screen.findByRole("link", { name: "Fang (Fatigue)" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
  expect(Object.fromEntries(new URLSearchParams(history.location.search))).toEqual(variant);
});

test("going back shows the same rows at the same scroll position", async () => {
  const many = Array.from({ length: 12 }, (_, at) => row(`Card ${at}`));
  const { history } = openApp(PATH, api(grid({ rows: many })).answers);
  await userEvent.click(
    await screen.findByRole("button", { name: "Show all 4 more main deck cards" }),
  );
  const scroller = () =>
    screen.getByRole("table", { name: "All matchups" }).parentElement as HTMLElement;
  scroller().scrollTop = 120;
  scroller().scrollLeft = 340;
  fireEvent.scroll(scroller());
  await userEvent.click(screen.getByRole("link", { name: "Ira" }));
  await waitFor(() => expect(screen.queryByRole("table", { name: "All matchups" })).toBeNull());
  history.back();
  await screen.findByRole("table", { name: "All matchups" });
  expect([scroller().scrollTop, scroller().scrollLeft]).toEqual([120, 340]);
  expect(screen.getByText("Card 11")).toBeVisible();
  // Again, this time without a click on the column's head.
  history.forward();
  await waitFor(() => expect(screen.queryByRole("table", { name: "All matchups" })).toBeNull());
  history.back();
  await screen.findByRole("table", { name: "All matchups" });
  expect([scroller().scrollTop, scroller().scrollLeft]).toEqual([120, 340]);
  expect(screen.getByText("Card 11")).toBeVisible();
  // The view switch opens the grid afresh.
  await userEvent.click(screen.getByText("One matchup"));
  await waitFor(() => expect(screen.queryByRole("table", { name: "All matchups" })).toBeNull());
  await userEvent.click(screen.getByText("All matchups"));
  await screen.findByRole("table", { name: "All matchups" });
  expect([scroller().scrollTop, scroller().scrollLeft]).toEqual([0, 0]);
  expect(screen.queryByText("Card 11")).toBeNull();
});

test("the equipment names only what differs from the default", async () => {
  openApp(PATH, api(geared()).answers);
  const hood = await screen.findByRole("button", { name: "Head against Fang: Hood" });
  expect(hood).toHaveTextContent("Hood");
  expect(hood).toHaveAttribute("title", "Hood");
  expect(screen.getByRole("button", { name: "Head against Ira: Mask" })).toHaveTextContent(/^$/);
  // Both hands are rows, and the section stands above the main deck.
  expect(screen.getByRole("button", { name: "Hands 1 against Ira: Knife" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Hands 2 against Ira: Knife" })).toBeVisible();
  const titles = screen.getAllByText(/^(Sideboard|Equipment|Main deck)$/);
  expect(titles.map((title) => title.textContent)).toEqual(["Sideboard", "Equipment", "Main deck"]);
});

test("a deck without equipment has no equipment section", async () => {
  openApp(PATH, api().answers);
  await screen.findByRole("table", { name: "All matchups" });
  expect(screen.queryByText("Equipment")).toBeNull();
});

test("the picker offers the slot's items and saves a choice at once", async () => {
  const { answers, seen } = api(geared());
  openApp(PATH, answers);
  await userEvent.click(await screen.findByRole("button", { name: "Chest against Ira: Tunic" }));
  const menu = screen.getByRole("menu", { name: "Chest against Ira" });
  const offered = within(menu).getAllByRole("menuitemradio");
  expect(offered.map((option) => option.textContent)).toEqual(["✓TunicDefault", LONG]);
  await userEvent.click(within(menu).getByRole("menuitemradio", { name: LONG }));
  expect(screen.queryByRole("menu")).toBeNull();
  const changed = screen.getByRole("button", { name: `Chest against Ira: ${LONG}` });
  expect(changed).toHaveAttribute("title", LONG);
  expect(changed).toHaveFocus();
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]).toEqual({
    path: "equipment",
    body: { plan: plan("Ira"), worn: "Tunic", replacement: LONG },
  });
});

test("choosing the default undoes a swap, choosing the worn item changes nothing", async () => {
  const { answers, seen } = api(geared());
  openApp(PATH, answers);
  await userEvent.click(await screen.findByRole("button", { name: "Head against Fang: Hood" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "Hood" }));
  expect(screen.queryByRole("menu")).toBeNull();
  expect(seen).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Head against Fang: Hood" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: /Mask/ }));
  const back = await screen.findByRole("button", { name: "Head against Fang: Mask" });
  expect(back).toHaveTextContent(/^$/);
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]?.body).toMatchObject({ worn: "Hood", replacement: "Mask" });
});

test("a refused item shows why and leaves the cell as it was", async () => {
  const { answers, record } = api(geared());
  openApp(PATH, {
    ...answers,
    "/api/decks/1/matchup/equipment": record("equipment", () =>
      json({ error: { code: "refused", message: "No free copy of Crown." } }, 422),
    ),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Head against Fang: Hood" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "Crown" }));
  expect(await screen.findByText("No free copy of Crown.")).toBeVisible();
  expect(await screen.findByRole("button", { name: "Head against Fang: Hood" })).toBeVisible();
});

test("a cell can't be changed again before its choice is saved", async () => {
  const { answers } = api(geared());
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const save = answers["/api/decks/1/matchup/equipment"] as (r: Request) => Promise<unknown>;
  openApp(PATH, {
    ...answers,
    "/api/decks/1/matchup/equipment": async (request: Request) => {
      await gate;
      return save(request);
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Head against Ira: Mask" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "Crown" }));
  const waiting = screen.getByRole("button", { name: "Head against Ira: Crown" });
  expect(waiting).toHaveAttribute("aria-busy", "true");
  await userEvent.click(waiting);
  expect(screen.queryByRole("menu")).toBeNull();
  release();
  await waitFor(() => expect(waiting).toHaveAttribute("aria-busy", "false"));
  await userEvent.click(waiting);
  expect(screen.getByRole("menu")).toBeVisible();
});

test("the keyboard reaches the equipment and works its picker", async () => {
  const { answers, seen } = api(geared());
  openApp(PATH, answers);
  (await screen.findByRole("button", { name: /^Side card against Dorinthea/ })).focus();
  await userEvent.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}");
  expect(screen.getByRole("button", { name: "Head against Dorinthea: Mask" })).toHaveFocus();
  await userEvent.keyboard("{End}");
  expect(screen.getByRole("button", { name: "Head against Ira: Mask" })).toHaveFocus();
  await userEvent.keyboard("{Home}{ArrowRight}");
  const hood = screen.getByRole("button", { name: "Head against Fang: Hood" });
  expect(hood).toHaveFocus();
  await userEvent.keyboard("+-");
  expect(screen.queryByRole("menu")).toBeNull();
  await userEvent.keyboard("{Enter}");
  const option = (name: RegExp) => screen.getByRole("menuitemradio", { name });
  expect(option(/Hood/)).toHaveFocus();
  await userEvent.keyboard("{Home}");
  expect(option(/Mask/)).toHaveFocus();
  await userEvent.keyboard("{ArrowUp}");
  expect(option(/Mask/)).toHaveFocus();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("menu")).toBeNull();
  expect(hood).toHaveFocus();
  await userEvent.keyboard("{Enter}{Home}{ArrowDown}{Enter}");
  expect(screen.getByRole("button", { name: "Head against Fang: Crown" })).toHaveFocus();
  await waitFor(() => expect(seen).toHaveLength(1));
  await userEvent.keyboard("{ArrowDown}{ArrowDown}");
  expect(cell("Red card", "Fang")).toHaveFocus();
});

test("the picker closes when the focus leaves it, and its own cell toggles it", async () => {
  openApp(PATH, api(geared()).answers);
  const hood = await screen.findByRole("button", { name: "Head against Fang: Hood" });
  await userEvent.click(hood);
  await userEvent.click(hood);
  expect(screen.queryByRole("menu")).toBeNull();
  await userEvent.click(hood);
  await userEvent.click(screen.getByText("Main deck"));
  expect(screen.queryByRole("menu")).toBeNull();
});

test("an equipment choice renders no card row", async () => {
  const { answers, state } = api(geared());
  openApp(PATH, answers);
  await userEvent.click(await screen.findByRole("button", { name: "Head against Ira: Mask" }));
  const before = reads.count;
  await userEvent.click(screen.getByRole("menuitemradio", { name: "Crown" }));
  await waitFor(() => expect(state.fetched).toBe(2));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Head against Ira: Crown" })).toHaveAttribute(
      "aria-busy",
      "false",
    ),
  );
  expect(reads.count).toBe(before);
});

/** The equipment saves of `api`, each held until `release` is called with its number. */
function held(answers: Record<string, unknown>, refused: number[] = []) {
  const save = answers["/api/decks/1/matchup/equipment"] as (r: Request) => Promise<unknown>;
  const releases: (() => void)[] = [];
  const gates = [0, 1].map((n) => new Promise<void>((resolve) => (releases[n] = resolve)));
  let calls = 0;
  return {
    release: (number: number) => releases[number]?.(),
    answers: {
      ...answers,
      "/api/decks/1/matchup/equipment": async (request: Request) => {
        const number = calls++;
        await gates[number];
        return refused.includes(number)
          ? json({ error: { code: "refused", message: "No free copy." } }, 422)
          : save(request);
      },
    },
  };
}

test.each([
  ["saved", []],
  ["refused", [1]],
])("a saved item stays while the next edit waits, also when that is %s", async (_, refused) => {
  const { answers, seen, state } = api(geared());
  const gated = held(answers, refused);
  openApp(PATH, gated.answers);
  await userEvent.click(await screen.findByRole("button", { name: /^Head against Dorinthea/ }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "Hood" }));
  await userEvent.click(screen.getByRole("button", { name: "Head against Ira: Mask" }));
  await userEvent.click(screen.getByRole("menuitemradio", { name: "Crown" }));
  gated.release(0);
  await waitFor(() => expect(seen).toHaveLength(1));
  await new Promise((resolve) => setTimeout(resolve, 50));
  // The grid still has the old item, so the cell keeps the saved one and offers nothing yet.
  expect(state.fetched).toBe(1);
  const first = screen.getByRole("button", { name: "Head against Dorinthea: Hood" });
  await userEvent.click(first);
  expect(screen.queryByRole("menu")).toBeNull();
  gated.release(1);
  await waitFor(() => expect(first).toHaveAttribute("aria-busy", "false"));
  expect(first).toHaveAccessibleName("Head against Dorinthea: Hood");
  const last = refused.length > 0 ? "Mask" : "Crown";
  expect(screen.getByRole("button", { name: `Head against Ira: ${last}` })).toBeVisible();
  expect(state.fetched).toBe(2);
});

test("a slot a matchup leaves empty says so and opens no picker", async () => {
  const start = geared();
  const second = start.equipment[1];
  if (second === undefined) throw new Error("no second hand");
  second.worn[1] = null;
  second.options[1] = [];
  openApp(PATH, api(start).answers);
  const empty = await screen.findByRole("button", { name: "Hands 2 against Fang: Empty" });
  expect(empty).toHaveAttribute("title", "Nothing worn here");
  await userEvent.click(empty);
  expect(screen.queryByRole("menu")).toBeNull();
});

test("another deck's grid starts with its own rows", async () => {
  const many = Array.from({ length: 12 }, (_, at) => row(`Card ${at}`));
  const { answers } = api(grid({ rows: many }));
  const { history } = openApp(PATH, {
    ...answers,
    "/api/decks/2/matchups/grid": grid({
      rows: many.map((r) => ({ ...r, start: 2, now: [2, 2, 2] })),
    }),
  });
  await userEvent.click(
    await screen.findByRole("button", { name: "Show all 4 more main deck cards" }),
  );
  history.push("/decks/2/matchups/all");
  await screen.findByRole("button", { name: /^Card 0 against Ira: 2/ });
  expect(screen.queryByText("Card 11")).toBeNull();
});

test("fast steps after Everywhere all count", async () => {
  const shown = (swap: SharedSwapOut) =>
    grid({
      swaps: [swap],
      rows: [row("Red card", { now: [3, 3 + swap.change, 3 + swap.change], shared: [-1, 0, 0] })],
    });
  const { state, share, held } = sharedSwap(-1, shown);
  openApp(PATH, {
    ...api().answers,
    "/api/decks/1/matchups/grid": () => shown(state.swap),
    "/api/decks/1/shared-swaps": share,
  });
  (await screen.findByRole("button", { name: /^Red card against Fang/ })).focus();
  await userEvent.keyboard("-");
  await userEvent.click(await screen.findByRole("button", { name: "Everywhere" }));
  await waitFor(() => expect(cell("Red card", "Fang")).toHaveFocus());
  await userEvent.keyboard("-");
  expect(cell("Red card", "Fang")).toHaveAccessibleName(/: 0,/);
  await userEvent.keyboard("{+}");
  await held.next();
  await held.next();
  // The second answer is there, the third step still waits: its count stays.
  await waitFor(() => expect(cell("Red card", "Ira")).toHaveAccessibleName(/: 0,/));
  expect(cell("Red card", "Fang")).toHaveAccessibleName(/: 1,/);
  await held.next();
  await waitFor(() => expect(cell("Red card", "Ira")).toHaveAccessibleName(/: 1,/));
  expect(state.changes).toEqual([-2, -3, -2]);
  expect(cell("Red card", "Fang")).toHaveAccessibleName(/: 1,/);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a swap id that comes back into use is named as it is shown", async () => {
  // Fang's swap goes from "one" to "two"; then sharing Ira's own change brings "one" back.
  const swap = (id: string, change: number, hero: string): SharedSwapOut => ({
    id,
    card: { name: "Red card", pitch: 1 },
    change,
    heroes: [hero],
    plans: [plan(hero)],
  });
  const red = (now: number[], shared: number[]) => [row("Red card", { now, shared })];
  let shown = grid({ swaps: [swap("one", -1, "Fang")], rows: red([3, 2, 2], [-1, 0, -1]) });
  const named: unknown[] = [];
  openApp(PATH, {
    ...api().answers,
    "/api/decks/1/matchups/grid": () => shown,
    "/api/decks/1/shared-swaps": async (request: Request) => {
      named.push(((await request.json()) as { again: string | null }).again);
      const swaps = [swap("two", -2, "Fang"), swap("one", -1, "Ira")];
      shown =
        named.length === 1
          ? grid({ swaps: swaps.slice(0, 1), rows: red([3, 1, 2], [-1, 0, -1]) })
          : grid({ swaps, rows: red([3, 1, 2], [-1, 0, 1]) });
      return shown;
    },
  });
  const user = userEvent.setup();
  (await screen.findByRole("button", { name: /^Red card against Fang/ })).focus();
  await user.keyboard("-");
  await user.click(await screen.findByRole("button", { name: "Everywhere" }));
  await waitFor(() => expect(cell("Red card", "Fang")).toHaveAccessibleName(/: 1,/));
  await user.click(cell("Red card", "Ira"));
  await user.click(screen.getByRole("button", { name: "Use in more matchups" }));
  expect(await screen.findByRole("group", { name: "Groups of heroes" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Use in these matchups" }));
  await waitFor(() => expect(cell("Red card", "Ira")).toHaveAccessibleName(/shared with Ira/));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  cell("Red card", "Ira").focus();
  await user.keyboard("-");
  await user.click(await screen.findByRole("button", { name: "Everywhere" }));
  await waitFor(() => expect(named).toEqual(["one", null, "one"]));
});
