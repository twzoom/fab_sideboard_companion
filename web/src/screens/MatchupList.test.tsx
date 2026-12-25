import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { MatchupsOut, RowFlagOut } from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";
import { page, plan, row, tab } from "../testing/matchups";

const flag = (short: string, message: string): RowFlagOut => ({
  level: "warning",
  code: short,
  short,
  message,
});

const attention = (hero: string, extra = {}) =>
  row(hero, {
    status: "needs_attention",
    flags: [flag("Match deck too big", `${hero} has 61 cards`)],
    ...extra,
  });

/** Open the screen; `list` is asked anew on every fetch. */
function open(list: () => MatchupsOut) {
  const answers = {
    ...ANSWERS,
    "/api/decks/1/matchups": () => list(),
    "/api/decks/1/matchup": (request: Request) =>
      page(new URL(request.url).searchParams.get("hero") ?? ""),
  };
  return openApp("/decks/1/matchups", answers);
}

const column = async () => within(await screen.findByRole("complementary", { name: "Matchups" }));
const find = async (text: string) => {
  const box = (await column()).getByRole("textbox", { name: "Find a hero" });
  await userEvent.clear(box);
  await userEvent.type(box, text);
};
const filter = async () =>
  (await column()).findByRole("button", { name: /^Needs attention \(\d+\)$/ });

test("a row shows its first flag short with +N and the rest in a tooltip", async () => {
  const flags = [flag("Core cut skipped", "Cut A skipped"), flag("Import adjusted", "Line B")];
  open(() => tab({ rows: [attention("Dorinthea", { flags })] }));
  const list = await column();
  expect(await list.findByText("Core cut skipped +1")).toBeVisible();
  await userEvent.hover(list.getByRole("link", { name: /Dorinthea/ }));
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Cut A skippedLine B");
});

test("the filter shows rows needing attention or without a hero, with their count", async () => {
  open(() =>
    tab({ rows: [attention("Dorinthea"), row("Fang"), row("Aggro", { without_hero: true })] }),
  );
  await userEvent.click(await filter());
  const list = await column();
  expect(await filter()).toHaveTextContent("Needs attention (2)");
  expect(await filter()).toHaveAttribute("aria-pressed", "true");
  expect(list.getByRole("link", { name: /Dorinthea/ })).toBeVisible();
  expect(list.getByRole("link", { name: /Aggro/ })).toBeVisible();
  expect(list.queryByRole("link", { name: /Fang/ })).toBeNull();
  expect(list.queryByRole("button", { name: "Not started (2)" })).toBeNull();
});

test("the filter combines with the search", async () => {
  open(() => tab({ rows: [attention("Dorinthea"), attention("Fang"), row("Kano")] }));
  await userEvent.click(await filter());
  await find("fang");
  const list = await column();
  expect(list.getAllByRole("link")).toHaveLength(1);
  await find("kano");
  expect(list.queryByRole("link")).toBeNull();
  expect(list.getByText("No matches")).toBeVisible();
});

test("the filter is hidden when nothing needs attention", async () => {
  open(() => tab());
  const list = await column();
  expect(await list.findByRole("link", { name: /Fang/ })).toBeVisible();
  expect(list.queryByRole("button", { name: /^Needs attention/ })).toBeNull();
});

test("a row that became Ready stays until another plan is opened", async () => {
  let fixed = false;
  const first = () => (fixed ? row("Dorinthea") : attention("Dorinthea"));
  open(() => tab({ rows: [first(), attention("Fang")] }));
  await userEvent.click(await filter());
  fixed = true;
  // Any action that answers with the list again.
  window.dispatchEvent(new Event("visibilitychange"));
  const list = await column();
  await waitFor(async () => expect(await filter()).toHaveTextContent("Needs attention (1)"));
  expect(list.getByRole("link", { name: /Dorinthea/ })).toBeVisible();
  await userEvent.click(list.getByRole("link", { name: /Fang/ }));
  await waitFor(() => expect(list.queryByRole("link", { name: /Dorinthea/ })).toBeNull());
});

test("search finds heroes by class and talent in every section", async () => {
  const traits = ["Light", "Warrior"];
  const other = ["Wizard"];
  open(() =>
    tab({
      rows: [row("Dorinthea", { traits }), row("Kano", { traits: other })],
      not_started: [{ hero: "Boltyn", label: "Boltyn", traits }],
      unreleased: [{ hero: "Olympia", label: "Olympia", release_date: null, traits }],
      covered: [{ hero: "Victor", label: "Victor", by: "Wall", traits }],
      archived: [{ plan: plan("Kassai"), label: "Kassai", reason: "banned", traits }],
    }),
  );
  await (await column()).findByRole("link", { name: /Kano/ });
  await find("warrior");
  const list = await column();
  for (const hero of ["Dorinthea", "Boltyn", "Olympia", "Victor", "Kassai"]) {
    expect(list.getByText(hero)).toBeVisible();
  }
  expect(list.queryByText("Kano")).toBeNull();
  // A label search leaves out the sections without a match.
  await find("victor");
  expect(list.getByText("Covered by Wall")).toBeVisible();
  expect(list.queryByRole("button", { name: /Archived|Unreleased|Not started/ })).toBeNull();
});

test("a search without a match says No matches", async () => {
  open(() => tab());
  await (await column()).findByRole("link", { name: /Fang/ });
  expect((await column()).queryByText("No matches")).toBeNull();
  await find("zzz");
  expect((await column()).getByText("No matches")).toBeVisible();
});

test("the Living Legend box shows only when a hero is missing", async () => {
  open(() => tab({ living_legend_missing: 0 }));
  await (await column()).findByRole("link", { name: /Fang/ });
  expect(screen.queryByText("Living Legend heroes without a matchup")).toBeNull();
});
