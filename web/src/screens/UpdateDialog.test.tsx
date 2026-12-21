import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { BoxOut, ErrorOut, UpdatedOut, UpdateOut } from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";

const BOX: BoxOut = {
  items: [{ kind: "pdf", name: "Fang deck list.pdf", size: 10, entry: 0 }],
  problems: [],
};

const STAGED: UpdateOut = {
  draft: "d1",
  view: {
    sources: "Decklist registration pdf only",
    hero: "Fang, Dracai of Blades",
    format: "Classic Constructed",
    no_changes: false,
    changes: ["Fabrary name changes"],
    kept_name: "Fang aggro",
    link_warning: null,
    splits: [
      { mode: "keep", title: "Keep my saved split", caption: "Decklist: 1 added", chosen: true },
      { mode: "infer", title: "Use Fabrary's split", caption: "Decklist: 2 moved", chosen: false },
    ],
    differences: ["Red card: saved 3 main"],
    groups: [{ title: "Added", lines: ["+1 Red card"] }],
    notes: [],
    log: ["+3 Red card"],
    split_kept_note: null,
  },
};

const UPDATED: UpdatedOut = {
  deck_id: 1,
  deck_name: "Fang aggro",
  pending: false,
  version_added: true,
  matchups_created: 2,
  matchups_waiting: false,
  warnings: [],
};

function pdf() {
  return new File(["%PDF-1.4"], "Fang deck list.pdf", { type: "application/pdf" });
}

async function openDialog() {
  await userEvent.click(await screen.findByRole("button", { name: "Update from Fabrary" }));
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  await screen.findByText(/PDF: Fang deck list.pdf/);
}

test("paste in the update dialog adds a card list and waits for Check update", async () => {
  openApp("/decks/1/deck", {
    ...ANSWERS,
    "/api/imports/check": {
      items: [{ kind: "text", name: null, size: 10, entry: 0 }],
      problems: [],
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Update from Fabrary" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.paste(dialog, { clipboardData: { files: [], getData: () => "Name: Deck" } });
  expect(await within(dialog).findByText("Card list: pasted text")).toBeVisible();
  expect(within(dialog).getByRole("button", { name: "Check update" })).toBeEnabled();
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove pasted text" }));
  expect(within(dialog).getByRole("button", { name: "Check update" })).toBeDisabled();
  fireEvent.paste(document.body, { clipboardData: { files: [], getData: () => "Name: Deck" } });
  expect(await within(dialog).findByText("Card list: pasted text")).toBeVisible();
});

test("a wrong hero is refused inside the dialog", async () => {
  const refused: ErrorOut = {
    error: { code: "import_failed", message: "A sync can't change a deck's hero." },
  };
  openApp("/decks/1/deck", {
    ...ANSWERS,
    "/api/imports/check": BOX,
    "/api/decks/1/update": () => Response.json(refused, { status: 422 }),
  });
  await openDialog();
  await userEvent.click(screen.getByRole("button", { name: "Check update" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("can't change a deck's hero");
});

test("the split choice stages again; confirm of a pending update opens the review", async () => {
  const splits: unknown[] = [];
  const { history } = openApp("/decks/1/deck", {
    ...ANSWERS,
    "/api/imports/check": BOX,
    "/api/decks/1/update": STAGED,
    "/api/decks/1/update/split": async (request: Request) => {
      splits.push(await request.json());
      return STAGED;
    },
    "/api/decks/1/update/confirm": { ...UPDATED, pending: true },
    "/api/decks/1/review": {
      state: "review",
      name: "Fang aggro",
      changes: [],
      breaks: [],
      causes: [],
      matchups: 0,
      preserving: 0,
      blockers: [],
      problem: null,
      can_apply: true,
    },
  });
  await openDialog();
  await userEvent.click(screen.getByRole("button", { name: "Check update" }));
  expect(await screen.findByText("Differences between the two · 1 card")).toBeVisible();
  await userEvent.click(screen.getByRole("radio", { name: /Use Fabrary's split/ }));
  await waitFor(() => expect(splits).toEqual([{ draft: "d1", split_mode: "infer" }]));
  await userEvent.click(screen.getByRole("button", { name: "Confirm update" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/review"));
});

test("an update that needs no review opens Matchups with a banner", async () => {
  const { history } = openApp("/decks/1/deck", {
    ...ANSWERS,
    "/api/imports/check": BOX,
    "/api/decks/1/update": STAGED,
    "/api/decks/1/update/confirm": UPDATED,
  });
  await openDialog();
  await userEvent.click(screen.getByRole("button", { name: "Check update" }));
  await userEvent.click(await screen.findByRole("button", { name: "Confirm update" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
  const banner = await screen.findByText("Deck updated.");
  expect(banner).toBeVisible();
  expect(screen.getByText("2 Fabrary matchups imported.")).toBeVisible();
});

test("a stale draft offers Check again", async () => {
  const stale: ErrorOut = { error: { code: "deck_changed", message: "The deck changed." } };
  let confirms = 0;
  openApp("/decks/1/deck", {
    ...ANSWERS,
    "/api/imports/check": BOX,
    "/api/decks/1/update": STAGED,
    "/api/decks/1/update/confirm": () => {
      confirms += 1;
      return Response.json(stale, { status: 422 });
    },
  });
  await openDialog();
  await userEvent.click(screen.getByRole("button", { name: "Check update" }));
  await userEvent.click(await screen.findByRole("button", { name: "Confirm update" }));
  const again = await screen.findByRole("button", { name: "Check again" });
  expect(confirms).toBe(1);
  await userEvent.click(again);
  expect(await screen.findByRole("button", { name: "Confirm update" })).toBeVisible();
});

test("no changes says so and offers Done", async () => {
  openApp("/decks/1/deck", {
    ...ANSWERS,
    "/api/imports/check": BOX,
    "/api/decks/1/update": {
      ...STAGED,
      view: { ...STAGED.view, no_changes: true, splits: [], groups: [], changes: [] },
    },
  });
  await openDialog();
  await userEvent.click(screen.getByRole("button", { name: "Check update" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/No changes\. The exports match/)).toBeVisible();
  expect(within(dialog).getByRole("button", { name: "Done" })).toBeVisible();
});
