import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { ErrorOut, ImportedOut } from "../client/types.gen";
import { ANSWERS, deckPage, FANG, openApp } from "../testing/app";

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
  expect(screen.getByRole("button", { name: "Export PDF" })).toBeVisible();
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
] as const)("without matchups to print there is no Export PDF (%j)", async (change, text) => {
  await bannerFor({ ...DONE, ...change });
  expect(await screen.findByText(text)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Export PDF" })).toBeNull();
});

test("Export PDF says why it can't print", async () => {
  const failed: ErrorOut = { error: { code: "nothing_to_print", message: "Nothing to print." } };
  await bannerFor(DONE, {
    "/api/decks/1/pdf": Response.json(failed, { status: 422 }),
    "/api/decks/1": deckPage(FANG),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Export PDF" }));
  expect(await screen.findByText("Nothing to print.")).toBeVisible();
});

test("Export PDF downloads the file", async () => {
  URL.createObjectURL = () => "blob:x";
  URL.revokeObjectURL = () => undefined;
  let asked = false;
  await bannerFor(DONE, {
    "/api/decks/1/pdf": () => {
      asked = true;
      return new Response("%PDF", {
        headers: {
          "content-type": "application/pdf",
          "content-disposition": "attachment; filename*=UTF-8''D%C3%A9j%C3%A0.pdf",
        },
      });
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Export PDF" }));
  await waitFor(() => expect(asked).toBe(true));
  expect(screen.queryByText(/went wrong|does not answer/)).toBeNull();
});
