import { screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ImportedOut } from "../client/types.gen";
import { ANSWERS, openApp, PRINT_ANSWERS } from "../testing/app";

const DONE: ImportedOut = {
  deck_id: 1,
  deck_name: "Fang aggro",
  matchups: "imported",
  matchups_created: 1,
  unclear_names: 0,
  unsided_cards: 0,
  unsided_copies: null,
  warnings: [],
};

async function bannerFor(done: ImportedOut, extra: Record<string, unknown> = {}) {
  const { history } = openApp("/decks", { ...ANSWERS, ...extra });
  await screen.findByText("2 decks");
  await history.push("/decks/1/matchups", { imported: done });
}

test("one matchup, no checks", async () => {
  await bannerFor(DONE);
  expect(await screen.findByText("Imported 1 matchup. Ready to export.")).toBeVisible();
  expect(screen.getByRole("link", { name: "Download PDF" })).toBeVisible();
  expect(screen.queryByText(/never sided/)).toBeNull();
  expect(screen.queryByText("Import notes")).toBeNull();
});

test("unknown copies show the cards only", async () => {
  await bannerFor({ ...DONE, unsided_cards: 1 });
  expect(await screen.findByText(/1 card is never sided in: /)).toBeVisible();
});

test.each([
  [{ matchups: "waiting", matchups_created: 0 }, /not imported yet/],
  [{ matchups: "none_in_export", matchups_created: 0 }, /no matchups yet/],
  [{ matchups: "imported", matchups_created: 0 }, /No matchups were imported/],
] as const)("without matchups to print there is no Download PDF (%j)", async (change, text) => {
  await bannerFor({ ...DONE, ...change });
  expect(await screen.findByText(text)).toBeVisible();
  expect(screen.queryByRole("link", { name: "Download PDF" })).toBeNull();
});

test("Download PDF leads to the Print tab with the download asked for", async () => {
  await bannerFor(DONE, PRINT_ANSWERS);
  const link = await screen.findByRole("link", { name: "Download PDF" });
  expect(link).toHaveAttribute("href", "/decks/1/print?download=true");
});
