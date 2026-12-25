import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { FlagViewOut, MatchupOut, MatchupsOut } from "../client/types.gen";
import { ANSWERS, deckPage, IRA, openApp } from "../testing/app";
import { gate } from "../testing/gate";
import { line, page, plan, row, sharedSwap, tab } from "../testing/matchups";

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
  expect(list.getByRole("button", { name: "Not started (2)" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  expect(list.getByText("Azalea")).not.toBeVisible();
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

test("the plan has the width: no column beside it, no link to the PDF", async () => {
  open(api().answers);
  expect(await screen.findByRole("heading", { name: "Dorinthea" })).toBeVisible();
  expect(screen.queryByRole("link", { name: "Preview the PDF" })).toBeNull();
  expect(screen.queryByRole("complementary", { name: "Print" })).toBeNull();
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
  await userEvent.click(screen.getByRole("button", { name: "Show fewer" }));
  expect(screen.queryByText("Card 11")).toBeNull();
  expect(screen.getByText("4 more main deck cards")).toBeVisible();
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

test("equipment sits in the side column, beside the cards, as on the deck page", async () => {
  const { answers } = api();
  open(answers);
  const equipment = await screen.findByRole("region", { name: "Equipment" });
  expect(equipment.closest("aside")).not.toBeNull();
  expect(screen.getByRole("region", { name: "Main deck" }).closest("aside")).toBeNull();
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

const WARNING: FlagViewOut = {
  level: "warning",
  kind: "warning",
  message: "Pitch curve is off.",
  fingerprint: "f".repeat(64),
  pair: null,
  code: "matchup.match_deck_over",
  short: "Match deck too big",
};
const STACKING: FlagViewOut = {
  level: "warning",
  kind: "stacking",
  message: "Two rules stack.",
  fingerprint: "e".repeat(64),
  code: "resolve.stacking",
  short: "Two rules stack",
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
    not_started: [{ hero: "Cindra", label: "Cindra", traits: [] }],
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
  await userEvent.click(await screen.findByRole("button", { name: "Not started (2)" }));
  await userEvent.click(await screen.findByRole("button", { name: /^Azalea/ }));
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
    heroes_to_pick: [{ hero: "Azalea", label: "Azalea", traits: [] }],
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
    "/api/decks/1/shared-swaps": record("share", () => ({ swaps: [] })),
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
      equipment: [],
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

test("suggestions that include this opponent are one closed line until opened", async () => {
  const offer = (key: string) => ({
    key,
    dismiss_key: key,
    text: [{ text: `You bring in 2 ${key} in 3 matchups. Make it one rule?`, strong: false }],
    needs_name: false,
  });
  const suggestion = (key: string, heroes: string[]) => ({
    text: [],
    heroes: heroes.join(", "),
    hero_names: heroes,
    offers: [offer(key)],
  });
  window.localStorage.clear();
  const { answers } = api({}, tab(), {
    "/api/decks/1/shared-rules": {
      rules: [],
      suggestions: [
        suggestion("Sink Below", ["Dorinthea", "Fang", "Ira"]),
        suggestion("Snatch", ["Dorinthea", "Fang", "Rhinar"]),
        suggestion("Pummel", ["Ira"]),
      ],
      hero_options: [],
      groups: [],
      group_hero_options: [],
      class_options: [],
    },
  });
  open(answers);
  const user = userEvent.setup();
  // Only the suggestions about Dorinthea count, not the one about Ira.
  const line = await screen.findByRole("button", { name: "2 suggestions" });
  expect(line).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
  await user.click(line);
  expect(screen.getByText(/Sink Below in 3 matchups/)).toBeVisible();
  expect(screen.getAllByRole("button", { name: "Preview" })).toHaveLength(2);
  await user.click(screen.getAllByRole("button", { name: "Dismiss" })[0] as HTMLElement);
  expect(screen.getByRole("button", { name: "1 suggestion" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("button", { name: /suggestion/ })).toBeNull();
});

test("plan badges show only when there is a plan to choose", async () => {
  const plain = { kind: "plain", name: "" } as const;
  const first = { kind: "first", name: "" } as const;
  const of = (hero: string, ...kinds: (typeof plain | typeof first)[]) =>
    page(hero, { plans: kinds.map((kind) => ({ hero, ...kind })) });
  const { answers } = api({
    Dorinthea: of("Dorinthea", plain),
    Fang: of("Fang", first),
    Ira: of("Ira", plain, first),
  });
  const badges = async (hero: string) => {
    const app = open(answers, `/decks/1/matchups?hero=${hero}`);
    const group = within(await screen.findByLabelText("Plans of this hero"));
    expect(group.getByRole("button", { name: "Add plan" })).toBeVisible();
    const found = group.queryAllByRole("link").map((link) => link.textContent);
    app.unmount();
    return found;
  };
  expect(await badges("Dorinthea")).toEqual([]);
  expect(await badges("Fang")).toEqual(["Going first"]);
  expect(await badges("Ira")).toEqual(["Plain", "Going first"]);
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

test("a Living Legend deck offers the missing heroes' matchups and creates them", async () => {
  const before = tab({ living_legend_missing: 2 });
  const after = tab({
    rows: [row("Dorinthea"), row("Azalea"), row("Cindra")],
    not_started: [],
    living_legend_missing: 0,
  });
  const { answers, seen } = api();
  let calls = 0;
  open({
    ...answers,
    "/api/decks/1/matchups": () => (calls > 0 ? after : before),
    "/api/decks/1/matchups/living-legends": () => {
      calls += 1;
      seen.push({ path: "living-legends", body: null });
      return after;
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Create 2 matchups" }));
  await waitFor(() => expect(seen).toHaveLength(1));
  await waitFor(() =>
    expect(screen.queryByText("Living Legend heroes without a matchup")).toBeNull(),
  );
});

test("only a Living Legend deck shows the missing heroes box", async () => {
  open(api().answers);
  await screen.findByText("Dorinthea");
  expect(screen.queryByText("Living Legend heroes without a matchup")).toBeNull();
});

/** The note calls, each with the hero and text it was sent. */
const noteCalls = (seen: { path: string; body: unknown }[]) =>
  seen.filter((call) => call.path === "note").map((call) => call.body);
const notesBox = () => screen.findByRole("textbox", { name: "Notes" });

test("a note is saved a moment after typing stops", async () => {
  const { answers, seen, record } = api();
  open({ ...answers, "/api/decks/1/matchup/note": record("note", () => page("Dorinthea")) });
  await userEvent.type(await notesBox(), "Keep");
  expect(screen.getByText("Saving…")).toBeVisible();
  expect(await screen.findByText("Saved", undefined, { timeout: 3000 })).toBeVisible();
  expect(noteCalls(seen)).toMatchObject([{ text: "Keep" }]);
  expect(await notesBox()).toHaveValue("Keep");
});

test("switching plans right after typing saves the note", async () => {
  const { answers, seen, record } = api();
  open({ ...answers, "/api/decks/1/matchup/note": record("note", () => page("Dorinthea")) });
  await userEvent.type(await notesBox(), "Keep");
  await userEvent.click(await screen.findByRole("link", { name: /Fang/ }));
  await screen.findByRole("heading", { name: "Fang" });
  await waitFor(() => expect(noteCalls(seen)).toHaveLength(1));
  expect(noteCalls(seen)).toMatchObject([{ plan: { hero: "Dorinthea" }, text: "Keep" }]);
});

test("a late answer never overwrites newer text", async () => {
  const { answers, seen, record } = api();
  let release: (() => void) | undefined;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  open({
    ...answers,
    "/api/decks/1/matchup/note": record("note", async (body) => {
      const { text } = body as { text: string };
      if (text === "Keep") await held;
      return page("Dorinthea", { note: text });
    }),
  });
  const box = await notesBox();
  await userEvent.type(box, "Keep");
  await waitFor(() => expect(noteCalls(seen)).toHaveLength(1), { timeout: 3000 });
  await userEvent.type(box, " blades");
  release?.();
  await waitFor(() => expect(noteCalls(seen)).toHaveLength(2), { timeout: 3000 });
  expect(noteCalls(seen)[1]).toMatchObject({ text: "Keep blades" });
  expect(await screen.findByText("Saved")).toBeVisible();
  expect(box).toHaveValue("Keep blades");
});

test("leaving the page right after typing saves the note", async () => {
  const { answers, seen, record } = api();
  open({ ...answers, "/api/decks/1/matchup/note": record("note", () => page("Dorinthea")) });
  await userEvent.type(await notesBox(), "Keep");
  await userEvent.click(screen.getByRole("link", { name: "Deck" }));
  await waitFor(() => expect(noteCalls(seen)).toMatchObject([{ text: "Keep" }]));
});

const over: FlagViewOut = { ...WARNING, message: "61 cards." };
const rowFlag = { level: "warning" as const, code: over.code, short: over.short, message: "x" };
const overRow = (hero: string) => row(hero, { status: "needs_attention", flags: [rowFlag] });

test("a warning shared by other matchups is acknowledged in all after confirming", async () => {
  const open1 = page("Dorinthea", { flags: { open: [over], infos: [], acknowledged: [] } });
  const list = tab({ rows: [overRow("Dorinthea"), overRow("Fang")] });
  const { answers, seen, record } = api({ Dorinthea: open1 }, list);
  open({
    ...answers,
    "/api/decks/1/matchups/acknowledge": record("acknowledge", () => tab()),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Acknowledge in all matchups" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Dorinthea",
    "Fang",
  ]);
  expect(seen.filter((call) => call.path === "acknowledge")).toHaveLength(0);
  await userEvent.click(dialog.getByRole("button", { name: "Acknowledge in 2 matchups" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(seen.filter((call) => call.path === "acknowledge").map((call) => call.body)).toEqual([
    { code: over.code },
  ]);
});

test("an error and a stacking flag offer no Acknowledge in all matchups", async () => {
  const error: FlagViewOut = { ...over, level: "error", kind: "error", fingerprint: "a" };
  const open1 = page("Dorinthea", {
    flags: { open: [error, STACKING], infos: [], acknowledged: [] },
  });
  const flags = [
    { ...rowFlag, level: "error" as const },
    { ...rowFlag, code: STACKING.code },
  ];
  const list = tab({ rows: [row("Dorinthea", { flags }), row("Fang", { flags })] });
  open(api({ Dorinthea: open1 }, list).answers);
  expect(await screen.findByRole("button", { name: "Acknowledge" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Acknowledge in all matchups" })).toBeNull();
});

test("no Acknowledge in all matchups when no other matchup has the warning", async () => {
  const open1 = page("Dorinthea", { flags: { open: [over], infos: [], acknowledged: [] } });
  const list = tab({ rows: [overRow("Dorinthea"), row("Fang")] });
  open(api({ Dorinthea: open1 }, list).answers);
  expect(await screen.findByRole("button", { name: "Acknowledge" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Acknowledge in all matchups" })).toBeNull();
});

test("fast steps after Everywhere all count", async () => {
  const { state, share, held } = sharedSwap(-1, (swap) => ({ swaps: [swap] }));
  const shown = () => {
    const { id, change } = state.swap;
    const red = line("Red card", { now: 3 + change, changed: true, shared: id });
    return page("Dorinthea", { editor: { sideboard: [], main: [red], equipment: [] } });
  };
  open({
    ...api().answers,
    "/api/decks/1/matchup": shown,
    "/api/decks/1/shared-swaps": share,
  });
  await userEvent.click(await screen.findByRole("button", { name: "Remove one Red card" }));
  await userEvent.click(await screen.findByRole("button", { name: "Everywhere" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await userEvent.click(screen.getByRole("button", { name: "Remove one Red card" }));
  await userEvent.click(screen.getByRole("button", { name: "Add one Red card" }));
  // The first step asked for the same count as the third, which still waits after two answers.
  await held.next();
  await held.next();
  await waitFor(() => expect(state.changes).toEqual([-2, -3]));
  await new Promise((resolve) => setTimeout(resolve, 50));
  await userEvent.click(screen.getByRole("button", { name: "Add one Red card" }));
  await held.next();
  await held.next();
  await waitFor(() => expect(state.changes).toEqual([-2, -3, -2, -1]));
  expect(await screen.findByText("2 (−1)")).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("fast steps of one plan all count, also back to a count asked for before", async () => {
  const held = gate();
  const sent: number[] = [];
  let now = 3;
  const shown = () =>
    page("Dorinthea", {
      editor: { sideboard: [], main: [line("Red card", { now })], equipment: [] },
    });
  let newCards = 0;
  open({
    ...api().answers,
    "/api/decks/1/matchup": shown,
    "/api/decks/1/matchup/new-cards": () => {
      newCards += 1;
      return { cards: [] };
    },
    "/api/decks/1/matchup/copies": async (request: Request) => {
      const { count } = (await request.json()) as { count: number };
      sent.push(count);
      await held.hold();
      now = count;
      return shown();
    },
  });
  const less = await screen.findByRole("button", { name: "Remove one Red card" });
  const more = screen.getByRole("button", { name: "Add one Red card" });
  await waitFor(() => expect(newCards).toBe(1));
  await userEvent.click(less);
  await userEvent.click(less);
  await userEvent.click(more);
  await held.next();
  await held.next();
  await waitFor(() => expect(sent).toEqual([2, 1, 2]));
  await new Promise((resolve) => setTimeout(resolve, 50));
  await userEvent.click(more);
  await held.next();
  await held.next();
  await waitFor(() => expect(sent).toEqual([2, 1, 2, 3]));
  // The new-card lines beside the plan are asked for again after the last edit.
  await waitFor(() => expect(newCards).toBe(2));
});

test("an unsaved note stays with its deck when another deck opens", async () => {
  const { answers } = api();
  const saved: string[] = [];
  const note = (deck: number) => async (request: Request) => {
    const { text } = (await request.json()) as { text: string };
    saved.push(`${deck}: ${text}`);
    return page("Dorinthea", { note: text });
  };
  // Both decks were open before: the frame goes from one to the other without loading.
  const { history } = open(
    {
      ...answers,
      "/api/decks/1/matchup/note": note(1),
      "/api/decks/2/matchups": tab(),
      "/api/decks/2/matchup": page("Dorinthea", { note: "Of deck two" }),
      "/api/decks/2/matchup/note": note(2),
    },
    "/decks/2/matchups",
  );
  await waitFor(async () => expect(await notesBox()).toHaveValue("Of deck two"));
  history.push("/decks/1/matchups");
  await screen.findByRole("heading", { name: "Fang aggro" });
  await waitFor(async () => expect(await notesBox()).toHaveValue(""));
  await userEvent.type(await notesBox(), "Mine");
  history.push("/decks/2/matchups");
  await screen.findByRole("heading", { name: "Blitz Ira" });
  await waitFor(async () => expect(await notesBox()).toHaveValue("Of deck two"));
  await waitFor(() => expect(saved).toEqual(["1: Mine"]));
});

test("the plans of a hero are a named group", async () => {
  open(api().answers);
  expect(await screen.findByRole("group", { name: "Plans of this hero" })).toBeVisible();
});
