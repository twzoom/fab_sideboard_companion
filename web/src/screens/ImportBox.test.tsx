import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import type { BoxOut, ErrorOut, FormatNeededOut, ImportedOut } from "../client/types.gen";
import { ANSWERS, deckPage, FANG, openApp } from "../testing/app";

const NO_DECKS = { ...ANSWERS, "/api/decks": [] };

const IMPORTED: ImportedOut = {
  deck_id: 1,
  deck_name: "Fang aggro",
  matchups: "imported",
  matchups_created: 8,
  unclear_names: 2,
  unsided_cards: 5,
  unsided_copies: 3,
  warnings: ["A line was left out."],
};

/** What a box that holds these (kind, name) pairs answers. */
function boxOf(...found: [string, string | null][]): BoxOut {
  return {
    items: found.map(([kind, name], entry) => ({ kind, name, size: 10, entry })),
    problems: [],
  };
}

function pdf(name = "Fang deck list.pdf") {
  return new File(["%PDF-1.4"], name, { type: "application/pdf" });
}

test("a dropped file waits for Import, which opens the deck on Matchups with a banner", async () => {
  const posted: unknown[] = [];
  const { history } = openApp("/decks", {
    ...NO_DECKS,
    "/api/imports/check": boxOf(["pdf", "Fang deck list.pdf"]),
    "/api/imports": async (request: Request) => {
      posted.push(await request.json());
      return IMPORTED;
    },
    "/api/decks/1": deckPage(FANG),
  });
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  expect(await screen.findByText(/Fang deck list.pdf/)).toBeVisible();
  expect(posted).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Import" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
  expect(await screen.findByText("Imported 8 matchups. Ready to export.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Download PDF" })).toBeVisible();
  expect(screen.getByText(/2 matchups don't name a hero yet/)).toBeVisible();
  expect(screen.getByText(/5 cards are never sided in, 3 copies too many/)).toBeVisible();
  expect(screen.getByText("Import notes")).toBeVisible();
  expect(posted).toHaveLength(1);
  expect((posted[0] as { entries: unknown[] }).entries).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await waitFor(() => expect(screen.queryByText(/Imported 8 matchups/)).toBeNull());
});

test("Import stays disabled while the deck list refreshes after creation", async () => {
  let finish!: () => void;
  const refresh = new Promise<void>((resolve) => {
    finish = resolve;
  });
  let created = false;
  const { history } = openApp("/decks", {
    ...ANSWERS,
    "/api/decks": async () => {
      if (!created) return [];
      await refresh;
      return [FANG];
    },
    "/api/imports/check": boxOf(["pdf", "Fang deck list.pdf"]),
    "/api/imports": () => {
      created = true;
      return IMPORTED;
    },
  });
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  const submit = await screen.findByRole("button", { name: "Import" });
  await userEvent.click(submit);
  await waitFor(() => expect(created).toBe(true));
  expect(submit).toBeDisabled();
  finish();
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
});

test("a pdf and a pasted card list go together", async () => {
  openApp("/decks", {
    ...NO_DECKS,
    "/api/imports/check": boxOf(["text", null], ["pdf", "Fang deck list.pdf"]),
  });
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  expect(await screen.findByText(/Card list: pasted text/)).toBeVisible();
  expect(screen.getByText(/PDF: Fang deck list.pdf/)).toBeVisible();
});

test("reads pasted text before the browser closes clipboard access", async () => {
  openApp("/decks", { ...NO_DECKS, "/api/imports/check": boxOf(["text", null]) });
  await screen.findByText("Welcome");
  const paste = new Event("paste") as Event & { clipboardData: unknown };
  let text = "Name: Deck";
  paste.clipboardData = { files: [], getData: () => text };
  fireEvent(window, paste);
  text = "";
  expect(await screen.findByText(/Card list: pasted text/)).toBeVisible();
});

test("pasting in a field or an unrelated dialog leaves the import alone", async () => {
  const alias = { hero: "Fang", aliases: ["F"], selected: null, in_card_data: true };
  let rows = [alias];
  openApp("/decks", {
    ...ANSWERS,
    "/api/aliases": (request: Request) => {
      if (request.method === "DELETE") rows = [];
      return { rows, options: ["Fang"] };
    },
  });
  const getData = vi.fn(() => "Not a deck");
  const clipboardData = { files: [], getData };
  const field = document.createElement("textarea");
  (await screen.findByRole("main")).append(field);
  fireEvent.paste(field, { clipboardData });
  await userEvent.click(screen.getByRole("button", { name: "Settings" }));
  fireEvent.paste(await screen.findByRole("dialog"), { clipboardData });
  const remove = await screen.findByRole("button", { name: "Remove F from Fang" });
  await userEvent.click(remove);
  await waitFor(() => expect(remove).not.toBeInTheDocument());
  fireEvent.paste(document.body, { clipboardData });
  expect(getData).not.toHaveBeenCalled();
});

test("drag feedback ends on drop and checking doesn't import the deck", async () => {
  let finish!: (box: BoxOut) => void;
  const check = new Promise<BoxOut>((resolve) => {
    finish = resolve;
  });
  openApp("/decks", { ...NO_DECKS, "/api/imports/check": () => check });
  const picker = await screen.findByRole("button", { name: /Choose files/ });
  const dataTransfer = { types: ["Files"], files: [pdf()] };
  fireEvent.dragOver(picker, { dataTransfer });
  expect(picker).toHaveAttribute("data-dragging");
  fireEvent.dragLeave(picker);
  expect(picker).not.toHaveAttribute("data-dragging");
  fireEvent.dragOver(picker, { dataTransfer });
  fireEvent.drop(picker, { dataTransfer });
  expect(picker).not.toHaveAttribute("data-dragging");
  expect(await screen.findByRole("status")).toHaveTextContent("Checking files");
  expect(picker).toHaveAttribute("aria-disabled", "true");
  expect(screen.queryByRole("button", { name: "Import" })).toBeNull();
  finish(boxOf(["pdf", "Fang deck list.pdf"]));
  expect(await screen.findByRole("button", { name: "Import" })).toBeEnabled();
  expect(screen.queryByRole("status")).toBeNull();
});

test("a file read failure is recoverable without losing the previous selection", async () => {
  openApp("/decks", { ...NO_DECKS, "/api/imports/check": boxOf(["pdf", "Fang deck list.pdf"]) });
  const input = await screen.findByTestId("file-input");
  await userEvent.upload(input, pdf());
  await screen.findByText(/PDF: Fang deck list.pdf/);
  const reader = vi.spyOn(FileReader.prototype, "readAsDataURL").mockImplementationOnce(() => {
    throw new DOMException("File unavailable");
  });
  try {
    await userEvent.upload(input, pdf("Replacement.pdf"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/choose|choosing/i);
    expect(screen.getByText(/PDF: Fang deck list.pdf/)).toBeVisible();
    await userEvent.upload(input, pdf());
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(await screen.findByRole("button", { name: "Import" })).toBeEnabled();
  } finally {
    reader.mockRestore();
  }
});

test("a refused file is said so", async () => {
  openApp("/decks", {
    ...NO_DECKS,
    "/api/imports/check": { items: [], problems: ["notes.docx is not a PDF or txt file."] },
  });
  await userEvent
    .setup({ applyAccept: false })
    .upload(await screen.findByTestId("file-input"), pdf("notes.docx"));
  expect(await screen.findByText("notes.docx is not a PDF or txt file.")).toBeVisible();
});

test("an open format is asked, then the import goes on", async () => {
  const formats: unknown[] = [];
  const asked: FormatNeededOut = {
    error: { code: "format_needed", message: "Choose a format.", options: ["CC", "LL"] },
  };
  openApp("/decks", {
    ...NO_DECKS,
    "/api/imports/check": boxOf(["pdf", "Fang deck list.pdf"]),
    "/api/imports": async (request: Request) => {
      const { format } = (await request.json()) as { format: string | null };
      formats.push(format);
      return format === null ? Response.json(asked, { status: 409 }) : IMPORTED;
    },
    "/api/decks/1": deckPage(FANG),
  });
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  await userEvent.click(await screen.findByRole("button", { name: "Import" }));
  expect(await screen.findByText("Choose a format.")).toBeVisible();
  expect(await screen.findByDisplayValue("Classic Constructed")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Import" }));
  await waitFor(() => expect(formats).toEqual([null, "CC"]));
});

test("an import error is shown and nothing opens", async () => {
  const failed: ErrorOut = {
    error: { code: "import_failed", message: "The card list and the pdf differ." },
  };
  const { history } = openApp("/decks", {
    ...NO_DECKS,
    "/api/imports/check": boxOf(["pdf", "Fang deck list.pdf"]),
    "/api/imports": Response.json(failed, { status: 422 }),
  });
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  await userEvent.click(await screen.findByRole("button", { name: "Import" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The card list and the pdf differ.");
  expect(history.location.pathname).toBe("/decks");
});

test("a removed file leaves the box", async () => {
  openApp("/decks", { ...NO_DECKS, "/api/imports/check": boxOf(["pdf", "Fang deck list.pdf"]) });
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  await userEvent.click(await screen.findByRole("button", { name: "Remove Fang deck list.pdf" }));
  expect(screen.queryByText(/Fang deck list.pdf/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Import" })).toBeNull();
});

test("the matchups page of a deck not just imported has no banner", async () => {
  const empty = {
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
  };
  openApp("/decks/1/matchups", { ...ANSWERS, "/api/decks/1/matchups": empty });
  expect(await screen.findByText(/No matchups yet/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
});

test("a format question goes away when the box changes", async () => {
  const asked: FormatNeededOut = {
    error: { code: "format_needed", message: "Choose a format.", options: ["CC", "LL"] },
  };
  openApp("/decks", {
    ...NO_DECKS,
    "/api/imports/check": boxOf(["pdf", "Fang deck list.pdf"]),
    "/api/imports": Response.json(asked, { status: 409 }),
  });
  await userEvent.upload(await screen.findByTestId("file-input"), pdf());
  await userEvent.click(await screen.findByRole("button", { name: "Import" }));
  expect(await screen.findByText("Choose a format.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Remove Fang deck list.pdf" }));
  expect(screen.queryByText("Choose a format.")).toBeNull();
  expect(screen.queryByDisplayValue("Classic Constructed")).toBeNull();
});
