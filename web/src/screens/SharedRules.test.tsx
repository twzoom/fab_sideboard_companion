import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test } from "vitest";
import type {
  OfferOut,
  PlanOut,
  PreviewOut,
  SharedRuleOut,
  SharedRulesOut,
  SuggestionOut,
} from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";
import { gate } from "../testing/gate";

const plan = (hero: string): PlanOut => ({ hero, kind: "plain", name: "" });

const offer = (key: string, heroes: string[], extra: Partial<OfferOut> = {}): OfferOut => ({
  key,
  dismiss_key: key,
  text: [
    { text: "You bring in 2 ", strong: false },
    { text: "Sink Below (red)", strong: true },
    { text: ` in ${heroes.length} matchups. Make it one rule?`, strong: false },
  ],
  needs_name: false,
  ...extra,
});

const suggestion = (
  key: string,
  heroes: string[],
  extra: Partial<OfferOut> = {},
): SuggestionOut => ({
  text: [],
  heroes: heroes.join(", "),
  hero_names: heroes,
  offers: [offer(key, heroes, extra)],
});

/** The same swap as a rule and as a new tag; the tag's stored key holds the count. */
function merged(count: number): SuggestionOut {
  const heroes = ["A", "B", "C"];
  return {
    text: [
      { text: `You bring in ${count} in 3 matchups whose heroes share no tag.`, strong: false },
    ],
    heroes: heroes.join(", "),
    hero_names: heroes,
    offers: [
      offer(`rule-${count}`, heroes),
      offer("tag", heroes, {
        dismiss_key: `tag|${count}`,
        needs_name: true,
        text: [{ text: "Tag them together?", strong: false }],
      }),
    ],
  };
}

const rule = (id: string, title: string, extra: Partial<SharedRuleOut> = {}): SharedRuleOut => ({
  rule_id: id,
  title,
  condition: "vs. aggro",
  lines: [{ index: 0, text: title, side: "remove", count: 1, editable: true }],
  heroes: [],
  opponent_tags: ["aggro"],
  classes_talents: [],
  reach: [
    { plan: plan("Dorinthea"), label: "Dorinthea", on: true },
    { plan: plan("Fang"), label: "Fang", on: false },
  ],
  is_swap: false,
  ...extra,
});

function pageOf(extra: Partial<SharedRulesOut> = {}): SharedRulesOut {
  return {
    rules: [rule("a", "-1 Red card"), rule("b", "-1 Blue card")],
    suggestions: [suggestion("k1", ["Dorinthea", "Fang", "Ira"])],
    hero_options: [
      { name: "Dorinthea", label: "Dorinthea" },
      { name: "Fang", label: "Fang" },
    ],
    groups: [{ name: "aggro", heroes: ["Dorinthea"] }],
    group_hero_options: ["Dorinthea", "Fang"],
    class_options: ["warrior"],
    ...extra,
  };
}

const preview = (): PreviewOut => ({
  draft: "d1",
  title: "Make it one rule: +2 Sink Below (red)",
  caption: "2 matchups change",
  blocked: "",
  entries: ["Dorinthea", "Fang"].map((hero) => ({
    plan: plan(hero),
    label: hero,
    in_pattern: hero === "Dorinthea",
    default_keep: hero === "Fang",
    now: { outs: [], ins: [], match_deck_count: 60, new_flags: [] },
    after: {
      outs: [],
      ins: [{ card: { name: "Sink Below", pitch: 1 }, count: 2 }],
      match_deck_count: 62,
      new_flags: [{ level: "warning", message: "Too many cards" }],
    },
  })),
});

/** The shared rules API: the page it answers with, and every call it was sent. */
function api(start: SharedRulesOut = pageOf()) {
  const seen: { method: string; path: string; body: unknown }[] = [];
  const state = { page: start };
  const call = (answer: (body: unknown) => unknown) => async (request: Request) => {
    const body =
      request.method === "GET"
        ? null
        : await request
            .clone()
            .json()
            .catch(() => null);
    seen.push({ method: request.method, path: new URL(request.url).pathname, body });
    return answer(body);
  };
  const same = call(() => state.page);
  const answers: Record<string, unknown> = {
    ...ANSWERS,
    "/api/decks/1/shared-rules": call(() => state.page),
    "/api/decks/1/shared-rules/reach": call(() => ({ heroes: ["Dorinthea", "Fang"] })),
    "/api/decks/1/shared-rules/a/move": call(() => {
      state.page = { ...state.page, rules: [...state.page.rules].reverse() };
      return state.page;
    }),
    "/api/decks/1/shared-rules/a": call((body) => {
      if (body === null) {
        state.page = { ...state.page, rules: state.page.rules.filter((r) => r.rule_id !== "a") };
      }
      return state.page;
    }),
    "/api/decks/1/shared-rules/a/plans": same,
    "/api/decks/1/groups": same,
    "/api/decks/1/groups/aggro/heroes": same,
    "/api/decks/1/suggestions/preview": call(preview),
    "/api/decks/1/suggestions/apply": call(() => {
      state.page = { ...state.page, suggestions: [] };
      return state.page;
    }),
  };
  return { seen, answers };
}

const OPEN = "/decks/1/matchups/rules";

beforeEach(() => window.localStorage.clear());

test("lists the suggestions, the rules in order and the groups", async () => {
  openApp(OPEN, api().answers);
  expect(await screen.findByText(/in 3 matchups\. Make it one rule\?/)).toBeVisible();
  expect(screen.getByText("Dorinthea, Fang, Ira")).toBeVisible();
  const rules = within(screen.getByRole("region", { name: "Shared rules" }));
  expect(rules.getByText("-1 Red card")).toBeVisible();
  expect(rules.getAllByText(/on in 1 of 2/)).toHaveLength(2);
  const groups = within(screen.getByRole("complementary", { name: "Opponent groups" }));
  expect(groups.getByText("aggro")).toBeVisible();
});

test("a dismissed suggestion stays away after a reload, until it is shown again", async () => {
  const { answers } = api();
  const first = openApp(OPEN, answers);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Dismiss" }));
  expect(screen.queryByText(/Make it one rule\?/)).toBeNull();
  expect(screen.getByText(/1 dismissed/)).toBeVisible();
  first.unmount();

  openApp(OPEN, answers);
  expect(await screen.findByText("No suggestions right now.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "show them again" }));
  expect(await screen.findByText(/Make it one rule\?/)).toBeVisible();
});

test("a suggestion with another pattern is not dismissed", async () => {
  window.localStorage.setItem("suggestions-dismissed:1", JSON.stringify(["k1"]));
  const changed = pageOf({ suggestions: [suggestion("k1-with-more", ["A", "B", "C", "D"])] });
  openApp(OPEN, api(changed).answers);
  expect(await screen.findByText(/in 4 matchups/)).toBeVisible();
});

test("previews a suggestion and applies it, keeping the matchups marked", async () => {
  const { answers, seen } = api();
  openApp(OPEN, answers);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Preview" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText("2 matchups change")).toBeVisible();
  expect(dialog.getAllByText("new: Too many cards")).toHaveLength(2);
  expect(dialog.getByText("not in the pattern")).toBeVisible();
  // Fang's surplus starts on keep; Dorinthea starts on the rule.
  const fang = dialog.getByRole("radiogroup", { name: /Fang: use the rule/ });
  expect(within(fang).getByLabelText("Keep as it is")).toBeChecked();
  await user.click(dialog.getByRole("button", { name: "Apply" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(seen.find((c) => c.path.endsWith("/apply"))?.body).toEqual({
    draft: "d1",
    keep: [plan("Fang")],
  });
  expect(await screen.findByText("No suggestions right now.")).toBeVisible();
});

test("a missing-tag suggestion asks for the group name first", async () => {
  const asks = pageOf({
    suggestions: [suggestion("m", ["A", "B", "C"], { needs_name: true })],
  });
  const { answers, seen } = api(asks);
  openApp(OPEN, answers);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Preview" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(seen.some((c) => c.path.endsWith("/preview"))).toBe(false);
  await user.type(dialog.getByLabelText("Group name"), "slow");
  await user.click(dialog.getByRole("button", { name: "Preview" }));
  expect(await dialog.findByText("2 matchups change")).toBeVisible();
  expect(seen.find((c) => c.path.endsWith("/preview"))?.body).toEqual({
    key: "m",
    tag_name: "slow",
  });
});

test("moves and deletes a rule", async () => {
  const { answers, seen } = api();
  openApp(OPEN, answers);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Move -1 Red card down" }));
  await waitFor(() =>
    expect(seen.find((c) => c.path.endsWith("/a/move"))?.body).toEqual({ step: 1 }),
  );
  // The server reversed the order: the first one now is the blue card.
  await user.click(await screen.findByRole("button", { name: "Delete -1 Red card" }));
  await user.click(
    within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete rule" }),
  );
  await waitFor(() => expect(screen.queryByText("-1 Red card")).toBeNull());
});

test("edits whom a rule applies to and its counts, and switches it off in a matchup", async () => {
  const { answers, seen } = api();
  openApp(OPEN, answers);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Edit -1 Red card" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText("Reaches 2 heroes.")).toBeVisible();
  const count = dialog.getByRole("textbox", { name: "Count of -1 Red card" });
  await user.clear(count);
  await user.type(count, "2");
  await user.click(dialog.getByRole("switch", { name: "Fang" }));
  await waitFor(() =>
    expect(seen.find((c) => c.path.endsWith("/a/plans"))?.body).toEqual({
      plan: plan("Fang"),
      on: true,
    }),
  );
  await user.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(seen.find((c) => c.method === "PUT" && c.path.endsWith("/a"))?.body).toEqual({
      heroes: [],
      opponent_tags: ["aggro"],
      classes_talents: [],
      counts: [{ index: 0, count: 2 }],
    }),
  );
});

test("warns that a group makes a shared swap a plain rule", async () => {
  const swap = pageOf({
    rules: [
      rule("a", "+2 Sink Below", {
        heroes: ["Dorinthea"],
        opponent_tags: [],
        is_swap: true,
      }),
    ],
  });
  openApp(OPEN, api(swap).answers);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Edit +2 Sink Below" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.queryByText(/no longer a shared swap/)).toBeNull();
  // The label names both the field and its list of options: the field comes first.
  await user.click(dialog.getAllByLabelText("Groups")[0] as HTMLElement);
  await user.click(await screen.findByRole("option", { name: "aggro" }));
  expect(await dialog.findByText(/no longer a shared swap/)).toBeVisible();
});

test("takes a hero out of a group and makes a new one", async () => {
  const { answers, seen } = api();
  openApp(OPEN, answers);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Take Dorinthea out of aggro" }));
  await waitFor(() =>
    expect(seen.find((c) => c.path.endsWith("/groups/aggro/heroes"))?.body).toEqual({
      heroes: [],
    }),
  );
  await user.click(screen.getByRole("button", { name: "New group" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
});

test("a failed page is told, and the toggle leads to the other views", async () => {
  openApp(OPEN, { ...ANSWERS });
  expect(await screen.findByRole("alert")).toHaveTextContent("No such deck.");
  expect(screen.getByRole("radio", { name: "Shared rules" })).toBeChecked();
});

test("a suggestion with two ways shows both, and Dismiss sends both away", async () => {
  const { answers } = api(pageOf({ suggestions: [merged(2)] }));
  openApp(OPEN, answers);
  const user = userEvent.setup();
  expect(await screen.findByText(/in 3 matchups whose heroes share no tag/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Preview as one rule" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Preview with a new tag" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.getByText("No suggestions right now.")).toBeVisible();
  expect(JSON.parse(window.localStorage.getItem("suggestions-dismissed:1") ?? "")).toEqual([
    "rule-2",
    "tag|2",
  ]);
});

test("a changed count brings both ways of a dismissed suggestion back", async () => {
  window.localStorage.setItem("suggestions-dismissed:1", JSON.stringify(["rule-2", "tag|2"]));
  const { answers } = api(pageOf({ suggestions: [merged(1)] }));
  openApp(OPEN, answers);
  expect(await screen.findByRole("button", { name: "Preview as one rule" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Preview with a new tag" })).toBeVisible();
});

test("a way dismissed before the two merged stays away until shown again", async () => {
  window.localStorage.setItem("suggestions-dismissed:1", JSON.stringify(["tag"]));
  const { answers } = api(pageOf({ suggestions: [merged(2)] }));
  openApp(OPEN, answers);
  const user = userEvent.setup();
  expect(await screen.findByRole("button", { name: "Preview" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Preview with a new tag" })).toBeNull();
  expect(screen.getByText(/1 dismissed/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "show them again" }));
  expect(screen.getByRole("button", { name: "Preview with a new tag" })).toBeVisible();
});

const refused = (message: string) =>
  Response.json({ error: { code: "refused", message } }, { status: 422 });

test("two heroes taken out of a group quickly are both gone", async () => {
  const start = pageOf({ groups: [{ name: "aggro", heroes: ["Dorinthea", "Fang", "Ira"] }] });
  const { answers } = api(start);
  let now = start;
  const sent: string[][] = [];
  const held = gate();
  openApp(OPEN, {
    ...answers,
    "/api/decks/1/shared-rules": () => now,
    "/api/decks/1/groups/aggro/heroes": async (request: Request) => {
      const { heroes } = (await request.json()) as { heroes: string[] };
      sent.push(heroes);
      await held.hold();
      now = { ...now, groups: [{ name: "aggro", heroes }] };
      return now;
    },
  });
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Take Dorinthea out of aggro" }));
  await user.click(screen.getByRole("button", { name: "Take Fang out of aggro" }));
  await held.next();
  await held.next();
  await waitFor(() => expect(sent).toEqual([["Fang", "Ira"], ["Ira"]]));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Take Fang out of aggro" })).toBeNull(),
  );
  expect(screen.queryByRole("button", { name: "Take Dorinthea out of aggro" })).toBeNull();
});

test("a preview that works clears the error of the one before", async () => {
  const { answers } = api(
    pageOf({ suggestions: [suggestion("m", ["A", "B", "C"], { needs_name: true })] }),
  );
  let tries = 0;
  openApp(OPEN, {
    ...answers,
    "/api/decks/1/suggestions/preview": () => {
      tries += 1;
      return tries === 1 ? refused("That name is taken.") : preview();
    },
  });
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Preview" }));
  const dialog = within(await screen.findByRole("dialog"));
  await user.type(dialog.getByLabelText("Group name"), "slow");
  await user.click(dialog.getByRole("button", { name: "Preview" }));
  expect(await dialog.findByText("That name is taken.")).toBeVisible();
  await user.type(dialog.getByLabelText("Group name"), "er");
  await user.click(dialog.getByRole("button", { name: "Preview" }));
  expect(await dialog.findByText("2 matchups change")).toBeVisible();
  expect(dialog.queryByText("That name is taken.")).toBeNull();
});

test("a rule or group change that works clears the error of the one before", async () => {
  const { answers } = api();
  let tries = 0;
  const once = (message: string) => () => {
    tries += 1;
    return tries % 2 === 1 ? refused(message) : pageOf();
  };
  openApp(OPEN, {
    ...answers,
    "/api/decks/1/shared-rules/a/move": once("Not moved."),
    "/api/decks/1/groups/aggro/heroes": once("Not taken out."),
  });
  const user = userEvent.setup();
  for (const [name, message] of [
    ["Move -1 Red card down", "Not moved."],
    ["Take Dorinthea out of aggro", "Not taken out."],
  ] as const) {
    await user.click(await screen.findByRole("button", { name }));
    expect(await screen.findByText(message)).toBeVisible();
    await user.click(screen.getByRole("button", { name }));
    await waitFor(() => expect(screen.queryByText(message)).toBeNull());
  }
});

test("the dialogs drop their error once the next try starts", async () => {
  const { answers } = api();
  let tries = 0;
  const once = (message: string) => () => {
    tries += 1;
    return tries % 2 === 1 ? refused(message) : pageOf();
  };
  openApp(OPEN, {
    ...answers,
    "/api/decks/1/shared-rules/a/plans": once("Not switched."),
  });
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Edit -1 Red card" }));
  const dialog = within(await screen.findByRole("dialog"));
  await user.click(dialog.getByRole("switch", { name: "Fang" }));
  expect(await dialog.findByText("Not switched.")).toBeVisible();
  await user.click(dialog.getByRole("switch", { name: "Fang" }));
  await waitFor(() => expect(dialog.queryByText("Not switched.")).toBeNull());
});

test("a new name for a group is tried again without the old error", async () => {
  const { answers } = api();
  const held = gate();
  let tries = 0;
  openApp(OPEN, {
    ...answers,
    "/api/decks/1/groups/aggro/name": async () => {
      tries += 1;
      if (tries > 1) await held.hold();
      return refused("That name is taken.");
    },
  });
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Rename" }));
  const dialog = within(await screen.findByRole("dialog"));
  await user.type(dialog.getByLabelText("Group name"), "s");
  await user.click(dialog.getByRole("button", { name: "Save" }));
  expect(await dialog.findByText("That name is taken.")).toBeVisible();
  await user.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(dialog.queryByText("That name is taken.")).toBeNull());
  await held.next();
  expect(await dialog.findByText("That name is taken.")).toBeVisible();
});
