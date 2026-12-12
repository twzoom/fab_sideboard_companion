import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type {
  EditorLineOut,
  FlagViewOut,
  MatchupOut,
  MatchupRowOut,
  MatchupsOut,
  PlanOut,
} from "../client/types.gen";
import { ANSWERS, deckPage, IRA, openApp } from "../testing/app";

const plan = (hero: string, kind: PlanOut["kind"] = "plain", name = ""): PlanOut => ({
  hero,
  kind,
  name,
});

const row = (hero: string, extra: Partial<MatchupRowOut> = {}): MatchupRowOut => ({
  plan: plan(hero),
  label: hero,
  status: "ready",
  reasons: [],
  turn_order: "",
  deck_size: 60,
  changes: "-",
  note: "",
  preferred: "",
  marker: "",
  covers: "",
  without_hero: false,
  ...extra,
});

const tab = (extra: Partial<MatchupsOut> = {}): MatchupsOut => ({
  rows: [row("Dorinthea"), row("Fang", { deck_size: 56 })],
  not_started: [
    { hero: "Azalea", label: "Azalea" },
    { hero: "Cindra", label: "Cindra" },
  ],
  unreleased: [],
  message: null,
  suggested: [],
  archived: [],
  archive_notices: [],
  restore_notices: [],
  covered: [],
  archive_suggestions: [],
  deck_target: 60,
  ...extra,
});

const line = (name: string, extra: Partial<EditorLineOut> = {}): EditorLineOut => ({
  key: { name, pitch: 1 },
  main: 3,
  side: 0,
  now: 3,
  start: 3,
  min_now: 0,
  changed: false,
  shared: "",
  ...extra,
});

const page = (hero: string, extra: Partial<MatchupOut> = {}): MatchupOut => ({
  title: `Deck vs. ${hero}`,
  plan: plan(hero),
  label: hero,
  full_name: null,
  status: "ready",
  archived_reason: null,
  reasons: [],
  turn_order: null,
  deck_turn_default: "first",
  tag_turn_order: null,
  note: "",
  fat_deck: false,
  fat_deck_option: true,
  fabrary_name: null,
  result: {
    outs: [],
    ins: [],
    loadout: [],
    match_deck_count: 60,
    turn_order: "First (default)",
    full_deck: [],
  },
  flags: { open: [], infos: [], acknowledged: [] },
  message: null,
  plans: [plan(hero)],
  preference: "",
  target: null,
  editor: {
    sideboard: [line("Side card", { main: 0, side: 1, now: 0, start: 0 })],
    main: [line("Red card"), line("Blue card")],
    equipment: [
      {
        group: "Head",
        icon: "head",
        worn: { name: "Helm", pitch: 0 },
        options: [{ name: "Spare helm", pitch: 0 }],
      },
    ],
  },
  without_hero: false,
  heroes_to_pick: [],
  deck_target: 60,
  ...extra,
});

const json = (body: unknown, status = 200) => Response.json(body, { status });
const refused = (message: string) => json({ error: { code: "refused", message } }, 422);

/** The API of the matchups tab: the plans by hero, and every call it was sent. */
function api(
  pages: Record<string, MatchupOut> = {},
  list: MatchupsOut = tab(),
  extra: Record<string, unknown> = {},
) {
  const seen: { path: string; body: unknown }[] = [];
  const record =
    (path: string, answer: (body: unknown) => Response | unknown) => async (request: Request) => {
      const body = request.method === "GET" ? null : await request.clone().json();
      seen.push({ path, body });
      return answer(body);
    };
  const answers: Record<string, unknown> = {
    ...ANSWERS,
    "/api/decks/1/matchups": record("matchups", () => list),
    "/api/decks/1/matchup": (request: Request) => {
      const hero = new URL(request.url).searchParams.get("hero") ?? "";
      const found = pages[hero] ?? page(hero);
      return hero === "Nobody"
        ? json({ error: { code: "matchup_not_found", message: "No such matchup." } }, 404)
        : found;
    },
    ...extra,
  };
  return { seen, answers, record };
}

function open(answers: Record<string, unknown>, path = "/decks/1/matchups") {
  return openApp(path, answers);
}

test("lists the plans with their status and Not started heroes", async () => {
  open(api().answers);
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  expect(await list.findByText("Dorinthea")).toBeVisible();
  expect(list.getByText("4 short of 60")).toBeVisible();
  expect(list.getByText("Not started (2)")).toBeVisible();
  expect(list.getByText("Azalea")).toBeVisible();
  // The first plan is open.
  expect(await screen.findByRole("heading", { name: "Dorinthea" })).toBeVisible();
});

test("a Silver Age deck is full at 40 cards", async () => {
  const list = tab({
    deck_target: 40,
    rows: [row("Dorinthea", { deck_size: 40 }), row("Fang", { deck_size: 38 })],
  });
  const { answers } = api({}, list);
  open(
    { ...answers, "/api/decks/2": deckPage(IRA), "/api/decks/2/matchups": list },
    "/decks/2/matchups",
  );
  const found = within(await screen.findByRole("complementary", { name: "Matchups" }));
  expect(await found.findByText("Ready")).toBeVisible();
  expect(found.getByText("2 short of 40")).toBeVisible();
});

test("search finds a hero by its label or full name", async () => {
  const list = tab({ rows: [row("Dorinthea Ironsong", { label: "Dori" }), row("Fang")] });
  open(api({}, list).answers);
  const found = within(await screen.findByRole("complementary", { name: "Matchups" }));
  await found.findByText("Dori");
  await userEvent.type(found.getByRole("textbox", { name: "Find a hero" }), "ironsong");
  expect(found.getByText("Dori")).toBeVisible();
  expect(found.queryByText("Fang")).toBeNull();
  expect(found.queryByText("Azalea")).toBeNull();
});

test("an open plan is chosen from the list and kept in the address", async () => {
  const { history } = open(api().answers);
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  await userEvent.click(await list.findByRole("link", { name: /Fang/ }));
  expect(await screen.findByRole("heading", { name: "Fang" })).toBeVisible();
  expect(history.location.search).toContain("hero=Fang");
});

test("switching heroes keeps the list's element, so its scroll stays", async () => {
  open(api().answers);
  const column = await screen.findByRole("complementary", { name: "Matchups" });
  const rows = await within(column).findAllByRole("link");
  await userEvent.click(rows[1] as HTMLElement);
  await screen.findByRole("heading", { name: "Fang" });
  expect(screen.getByRole("complementary", { name: "Matchups" })).toBe(column);
  expect(within(column).getAllByRole("link")[1]).toBe(rows[1]);
});

test("a step shows at once and then the server's answer", async () => {
  const saved = page("Dorinthea", {
    result: { ...(page("x").result as NonNullable<MatchupOut["result"]>), match_deck_count: 59 },
    editor: {
      sideboard: [],
      main: [line("Red card", { now: 2, changed: true }), line("Blue card")],
      equipment: [],
    },
  });
  const { answers, record } = api();
  let answer: (() => void) | undefined;
  const slow = new Promise<void>((resolve) => {
    answer = resolve;
  });
  open({
    ...answers,
    "/api/decks/1/matchup/copies": record("copies", async () => {
      await slow;
      return saved;
    }),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Remove one Red card" }));
  // The count shows before the server has answered; the rest of the page waits.
  expect(await screen.findByText("2 (−1)")).toBeVisible();
  expect(screen.getByText("60 of 60 cards")).toBeVisible();
  answer?.();
  expect(await screen.findByText("59 of 60 cards")).toBeVisible();
});

test("a save that fails after switching heroes still says why", async () => {
  const { answers, record } = api();
  let answer: (() => void) | undefined;
  const slow = new Promise<void>((resolve) => {
    answer = resolve;
  });
  open({
    ...answers,
    "/api/decks/1/matchup/note": record("note", async () => {
      await slow;
      return refused("Not saved.");
    }),
  });
  await userEvent.type(await screen.findByRole("textbox", { name: "Notes" }), "Keep");
  await userEvent.click(await screen.findByRole("link", { name: /Fang/ }));
  await screen.findByRole("heading", { name: "Fang" });
  answer?.();
  expect(await screen.findByText("Not saved.")).toBeVisible();
});

test("archiving the open hero makes its plan read only", async () => {
  const before = tab({
    archive_suggestions: [{ hero: "Dorinthea", label: "Dorinthea", reason: "banned", plans: 1 }],
  });
  const { answers, seen } = api();
  let archived = false;
  open({
    ...answers,
    "/api/decks/1/matchups": () => (archived ? tab() : before),
    "/api/decks/1/matchup": () =>
      archived ? page("Dorinthea", { archived_reason: "banned" }) : page("Dorinthea"),
    "/api/decks/1/matchups/archive": async (request: Request) => {
      seen.push({ path: "archive", body: await request.json() });
      archived = true;
      return tab();
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Archive 1 matchup" }));
  expect(await screen.findByText(/Archived \(banned\)/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Remove one Red card" })).toBeDisabled();
});

test("a copy that can't be saved goes back and says why", async () => {
  const { answers, seen, record } = api();
  open({
    ...answers,
    "/api/decks/1/matchup/copies": record("copies", () =>
      refused("The plan's rules don't allow it."),
    ),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Remove one Red card" }));
  expect(await screen.findByText("The plan's rules don't allow it.")).toBeVisible();
  expect(screen.getAllByText("3")).toHaveLength(2);
  expect(screen.queryByText("2 (−1)")).toBeNull();
  expect(seen.find((call) => call.path === "copies")?.body).toMatchObject({
    card: "Red card",
    pitch: 1,
    count: 2,
    plan: { hero: "Dorinthea", kind: "plain", name: "" },
  });
});

test("the buttons stop at the card's limits", async () => {
  const lines = [
    line("Red card", { main: 3, side: 0, now: 3, min_now: 3 }),
    line("Blue card", { main: 3, side: 0, now: 3 }),
  ];
  const { answers } = api({
    Dorinthea: page("Dorinthea", { editor: { sideboard: [], main: lines, equipment: [] } }),
  });
  open(answers);
  expect(await screen.findByRole("button", { name: "Remove one Red card" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Add one Red card" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Remove one Blue card" })).toBeEnabled();
});

test("only a few main deck cards show until Show all", async () => {
  const many = Array.from({ length: 12 }, (_, at) => line(`Card ${at}`));
  const { answers } = api({
    Dorinthea: page("Dorinthea", { editor: { sideboard: [], main: many, equipment: [] } }),
  });
  open(answers);
  expect(await screen.findByText("4 more main deck cards")).toBeVisible();
  expect(screen.queryByText("Card 11")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Show all" }));
  expect(screen.getByText("Card 11")).toBeVisible();
});

test("equipment: a click wears the item; a refusal says so", async () => {
  const worn = page("Dorinthea", {
    editor: {
      sideboard: [],
      main: [],
      equipment: [
        {
          group: "Head",
          icon: "head",
          worn: { name: "Spare helm", pitch: 0 },
          options: [{ name: "Helm", pitch: 0 }],
        },
      ],
    },
  });
  const { answers, seen, record } = api();
  open({ ...answers, "/api/decks/1/matchup/equipment": record("equipment", () => worn) });
  await userEvent.click(await screen.findByRole("button", { name: "Spare helm" }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Spare helm" })).toHaveAttribute(
      "aria-pressed",
      "true",
    ),
  );
  expect(seen.find((call) => call.path === "equipment")?.body).toMatchObject({
    worn: "Helm",
    replacement: "Spare helm",
  });
});

test("equipment that is refused says why", async () => {
  const { answers, record } = api();
  open({
    ...answers,
    "/api/decks/1/matchup/equipment": record("equipment", () =>
      refused("Only an item of the same slot can."),
    ),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Spare helm" }));
  expect(await screen.findByText("Only an item of the same slot can.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Helm" })).toHaveAttribute("aria-pressed", "true");
});

test("turn order is saved by the server and a refusal says so", async () => {
  const second = page("Dorinthea", { turn_order: "second" });
  const { answers, seen, record } = api();
  open({ ...answers, "/api/decks/1/matchup/turn-order": record("order", () => second) });
  await userEvent.click(await screen.findByText("Go second"));
  await waitFor(() =>
    expect(seen.find((call) => call.path === "order")?.body).toMatchObject({ order: "second" }),
  );
  await waitFor(() => expect(screen.getByDisplayValue("second")).toBeChecked());
});

test("turn order that is refused says why", async () => {
  const { answers, record } = api();
  open({
    ...answers,
    "/api/decks/1/matchup/turn-order": record("order", () => refused("No turn order here.")),
  });
  await userEvent.click(await screen.findByText("Go first"));
  expect(await screen.findByText("No turn order here.")).toBeVisible();
});

test("a built-in plan shows its preference instead of a choice", async () => {
  const first = page("Dorinthea", {
    plan: plan("Dorinthea", "first"),
    plans: [plan("Dorinthea"), plan("Dorinthea", "first")],
    preference: "Use this plan when you go first.",
  });
  open(api({ Dorinthea: first }).answers);
  expect(await screen.findByText("Use this plan when you go first.")).toBeVisible();
  expect(screen.queryByText("Go second")).toBeNull();
});

test("the note is saved when the box loses focus, and kept when the save fails", async () => {
  const { answers, seen, record } = api();
  open({ ...answers, "/api/decks/1/matchup/note": record("note", () => refused("Not saved.")) });
  const box = await screen.findByRole("textbox", { name: "Notes" });
  await userEvent.type(box, "Keep the blades");
  await userEvent.tab();
  expect(await screen.findByText("Not saved.")).toBeVisible();
  expect(box).toHaveValue("Keep the blades");
  expect(seen.find((call) => call.path === "note")?.body).toMatchObject({
    text: "Keep the blades",
  });
});

test("a note that is saved shows in the print preview", async () => {
  const saved = page("Dorinthea", { note: "Keep the blades" });
  const { answers, record } = api();
  open({ ...answers, "/api/decks/1/matchup/note": record("note", () => saved) });
  await userEvent.type(await screen.findByRole("textbox", { name: "Notes" }), "Keep the blades");
  await userEvent.tab();
  const sheet = within(await screen.findByRole("region", { name: "Print preview" }));
  expect(await sheet.findByText("Keep the blades")).toBeVisible();
});

const WARNING: FlagViewOut = {
  level: "warning",
  kind: "warning",
  message: "Pitch curve is off.",
  fingerprint: "f".repeat(64),
  pair: null,
};
const STACKING: FlagViewOut = {
  level: "warning",
  kind: "stacking",
  message: "Two rules stack.",
  fingerprint: "e".repeat(64),
  pair: { first: "a", second: "b" },
};

test("a warning is acknowledged and then can be withdrawn", async () => {
  const open1 = page("Dorinthea", { flags: { open: [WARNING], infos: [], acknowledged: [] } });
  const done = page("Dorinthea", { flags: { open: [], infos: [], acknowledged: [WARNING] } });
  const { answers, seen, record } = api({ Dorinthea: open1 });
  open({
    ...answers,
    "/api/decks/1/matchup/acknowledge": record("ack", () => done),
    "/api/decks/1/matchup/withdraw": record("withdraw", () => open1),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
  await userEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
  await screen.findByRole("button", { name: "Acknowledge" });
  expect(seen.map((call) => call.path).filter((path) => path !== "matchups")).toEqual([
    "ack",
    "withdraw",
  ]);
  expect(seen.find((call) => call.path === "ack")?.body).toMatchObject({
    fingerprint: WARNING.fingerprint,
  });
});

test("a stacking flag is acknowledged for its pair of rules", async () => {
  const open1 = page("Dorinthea", { flags: { open: [STACKING], infos: [], acknowledged: [] } });
  const { answers, seen, record } = api({ Dorinthea: open1 });
  open({ ...answers, "/api/decks/1/matchup/acknowledge-pair": record("pair", () => open1) });
  await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
  await waitFor(() => expect(seen.some((call) => call.path === "pair")).toBe(true));
  expect(seen.find((call) => call.path === "pair")?.body).toMatchObject({
    first: "a",
    second: "b",
  });
});

test("an error flag has no acknowledge button", async () => {
  const error: FlagViewOut = { ...WARNING, level: "error", kind: "error" };
  open(
    api({ Dorinthea: page("Dorinthea", { flags: { open: [error], infos: [], acknowledged: [] } }) })
      .answers,
  );
  expect(await screen.findByText("Pitch curve is off.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
});

test("Add all creates every missing matchup in one call", async () => {
  const after = tab({ rows: [row("Dorinthea"), row("Azalea"), row("Cindra")], not_started: [] });
  const { answers, seen } = api();
  let calls = 0;
  open({
    ...answers,
    "/api/decks/1/matchups": async (request: Request) => {
      if (request.method === "GET") return calls > 0 ? after : tab();
      calls += 1;
      seen.push({ path: "create", body: await request.json() });
      return after;
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Add all 2" }));
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]?.body).toEqual({ heroes: ["Azalea", "Cindra"] });
  expect(await screen.findByText("Cindra")).toBeVisible();
  expect(screen.queryByText(/Not started/)).toBeNull();
});

test("a Not started hero creates its matchup and opens it", async () => {
  const after = tab({
    rows: [row("Dorinthea"), row("Azalea")],
    not_started: [{ hero: "Cindra", label: "Cindra" }],
  });
  const { answers, seen } = api();
  const { history } = open({
    ...answers,
    "/api/decks/1/matchups": async (request: Request) => {
      if (request.method === "GET") return tab();
      seen.push({ path: "create", body: await request.json() });
      return after;
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: /Azalea/ }));
  await waitFor(() => expect(history.location.search).toContain("hero=Azalea"));
  expect(seen[0]?.body).toEqual({ heroes: ["Azalea"] });
});

test("illegal heroes are archived with one click", async () => {
  const before = tab({
    archive_suggestions: [{ hero: "Fang", label: "Fang", reason: "banned in CC", plans: 2 }],
  });
  const after = tab({ rows: [row("Dorinthea")] });
  const { answers, seen } = api();
  open({
    ...answers,
    "/api/decks/1/matchups": before,
    "/api/decks/1/matchups/archive": async (request: Request) => {
      seen.push({ path: "archive", body: await request.json() });
      return after;
    },
  });
  expect(await screen.findByText(/banned in CC/)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Archive 2 matchups" }));
  await waitFor(() => expect(seen).toHaveLength(1));
  expect(seen[0]?.body).toEqual({ heroes: ["Fang"] });
});

test("an unclear name gets its hero from the picker and opens the new plan", async () => {
  const unclear = page("Aggro", {
    without_hero: true,
    fabrary_name: "Aggro",
    heroes_to_pick: [{ hero: "Azalea", label: "Azalea" }],
  });
  const list = tab({ rows: [row("Aggro", { without_hero: true })] });
  const picked = page("Azalea");
  const { answers, seen, record } = api({ Aggro: unclear, Azalea: picked }, list);
  const { history } = open({
    ...answers,
    "/api/decks/1/matchup/hero": record("hero", () => picked),
  });
  expect(await screen.findByRole("button", { name: "Pick hero" })).toBeVisible();
  await userEvent.click(screen.getByRole("combobox", { name: "Hero" }));
  await userEvent.click(await screen.findByRole("option", { name: "Azalea" }));
  await userEvent.click(screen.getByRole("button", { name: "Pick hero" }));
  await waitFor(() => expect(history.location.search).toContain("hero=Azalea"));
  expect(seen.find((call) => call.path === "hero")?.body).toMatchObject({ hero: "Azalea" });
});

test("an archived plan is read only and says why", async () => {
  const archived = page("Dorinthea", { archived_reason: "banned in CC" });
  open(api({ Dorinthea: archived }).answers);
  expect(await screen.findByText(/Archived \(banned in CC\)/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Remove one Red card" })).toBeDisabled();
  expect(screen.getByRole("textbox", { name: "Notes" })).toBeDisabled();
});

test("a plan that is not there says so and links back", async () => {
  open(api().answers, "/decks/1/matchups?hero=Nobody");
  expect(await screen.findByText("No such matchup")).toBeVisible();
  expect(screen.getByRole("link", { name: "Back to the first matchup" })).toBeVisible();
});

test("a deck that needs a default loadout shows the message and no plans", async () => {
  const list = tab({
    rows: [],
    not_started: [],
    message: "Pick the default loadout on the Deck tab first.",
  });
  open(api({}, list).answers);
  expect(await screen.findByText("Pick the default loadout on the Deck tab first.")).toBeVisible();
});

test("the preview shows what comes in and out", async () => {
  const changed = page("Dorinthea", {
    result: {
      outs: [{ card: { name: "Red card", pitch: 1 }, count: 1 }],
      ins: [{ card: { name: "Side card", pitch: 1 }, count: 2 }],
      loadout: [],
      match_deck_count: 61,
      turn_order: "First",
      full_deck: [],
    },
    note: "Block early",
  });
  open(api({ Dorinthea: changed }).answers);
  const sheet = within(await screen.findByRole("region", { name: "Print preview" }));
  expect(sheet.getByText("+2")).toBeVisible();
  expect(sheet.getByText("−1")).toBeVisible();
  expect(sheet.getByText("61 cards")).toBeVisible();
  expect(sheet.getByText("Block early")).toBeVisible();
});

test("an acknowledged stacking flag is withdrawn for its pair of rules", async () => {
  const done = page("Dorinthea", { flags: { open: [], infos: [], acknowledged: [STACKING] } });
  const { answers, seen, record } = api({ Dorinthea: done });
  open({ ...answers, "/api/decks/1/matchup/withdraw-pair": record("unpair", () => done) });
  await userEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
  await waitFor(() => expect(seen.some((call) => call.path === "unpair")).toBe(true));
  expect(seen.find((call) => call.path === "unpair")?.body).toMatchObject({
    first: "a",
    second: "b",
  });
});

test("a swap other matchups share asks here only or everywhere", async () => {
  const shared = page("Dorinthea", {
    editor: {
      sideboard: [],
      main: [line("Red card", { now: 2, changed: true, shared: "swap-1" }), line("Blue card")],
      equipment: [],
    },
  });
  const { answers, seen, record } = api({ Dorinthea: shared });
  open({
    ...answers,
    "/api/decks/1/matchup/copies": record("copies", () => shared),
    "/api/decks/1/shared-swaps": record("share", () => ({})),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Remove one Red card" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/shared with other matchups/)).toBeVisible();
  await userEvent.click(within(dialog).getByRole("button", { name: "Everywhere" }));
  await waitFor(() => expect(seen.filter((call) => call.path === "share")).toHaveLength(1));
  expect(seen.find((call) => call.path === "share")?.body).toEqual({
    card: "Red card",
    pitch: 1,
    change: -2,
    plans: [],
    again: "swap-1",
  });
  expect(seen.some((call) => call.path === "copies")).toBe(false);
});

test("a changed card offers to use the swap in more matchups", async () => {
  const changed = page("Dorinthea", {
    editor: {
      sideboard: [],
      main: [line("Red card", { now: 2, changed: true }), line("Blue card")],
      equipment: [],
    },
  });
  const { answers } = api({ Dorinthea: changed });
  open({
    ...answers,
    "/api/decks/1/matchups/grid": {
      columns: [{ plan: plan("Dorinthea"), label: "Dorinthea", deck_size: 60 }],
      rows: [],
      swaps: [],
      groups: [],
      message: null,
      deck_target: 60,
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Use in more matchups" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("Take out 1 Red card")).toBeVisible();
  expect(within(dialog).getByRole("checkbox", { name: "Dorinthea" })).toBeVisible();
});

test("a suggestion that includes this opponent shows on its plan and can be dismissed", async () => {
  const suggestion = {
    key: "k",
    text: [{ text: "You bring in 2 Sink Below in 3 matchups. Make it one rule?", strong: false }],
    heroes: "Dorinthea, Fang, Ira",
    hero_names: ["Dorinthea", "Fang", "Ira"],
    needs_name: false,
  };
  const other = { ...suggestion, key: "o", hero_names: ["Ira"], heroes: "Ira" };
  window.localStorage.clear();
  const { answers } = api({}, tab(), {
    "/api/decks/1/shared-rules": {
      rules: [],
      suggestions: [suggestion, other],
      hero_options: [],
      groups: [],
      group_hero_options: [],
      class_options: [],
    },
  });
  open(answers);
  expect(await screen.findByText(/in 3 matchups\. Make it one rule\?/)).toBeVisible();
  // Only the suggestion about Dorinthea shows, not the one about Ira.
  expect(screen.getAllByRole("button", { name: "Dismiss" })).toHaveLength(1);
  await userEvent.setup().click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByText(/Make it one rule\?/)).toBeNull();
});

test("a suggestion that can't be fetched never blocks the plan", async () => {
  open(api().answers);
  expect(await screen.findByRole("heading", { name: "Dorinthea" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
});

test("a copy edit fetches the suggestions again", async () => {
  const empty = {
    rules: [],
    suggestions: [],
    hero_options: [],
    groups: [],
    group_hero_options: [],
    class_options: [],
  };
  const { answers, seen, record } = api();
  open({
    ...answers,
    "/api/decks/1/shared-rules": record("rules", () => empty),
    "/api/decks/1/matchup/copies": record("copies", () => page("Dorinthea")),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Remove one Red card" }));
  await waitFor(() =>
    expect(seen.filter((call) => call.path === "rules").length).toBeGreaterThan(1),
  );
});

test("a new sideboard card suggested for the open plan shows as an info line with Dismiss", async () => {
  const dismissed: unknown[] = [];
  const { answers } = api({}, tab(), {
    "/api/decks/1/matchup/new-cards": {
      cards: [
        {
          key: { name: "Anothos", pitch: 0 },
          matchups: [
            {
              plan: plan("Dorinthea"),
              label: "Dorinthea",
              reasons: ["a reason"],
              flag: "New sideboard card Anothos: a reason.",
            },
          ],
        },
      ],
    },
    "/api/decks/1/new-cards/dismiss-matchup": async (request: Request) => {
      dismissed.push(await request.json());
      return new Response(null, { status: 204 });
    },
  });
  open(answers);
  expect(await screen.findByText("New sideboard card Anothos: a reason.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await waitFor(() =>
    expect(dismissed).toEqual([{ card: { name: "Anothos", pitch: 0 }, plan: plan("Dorinthea") }]),
  );
});
