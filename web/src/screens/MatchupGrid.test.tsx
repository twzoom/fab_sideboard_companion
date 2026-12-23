import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import type { GridOut, GridRowOut, PlanOut } from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";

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
