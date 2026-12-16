import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test } from "vitest";
import type { ErrorOut, PdfSettingsModel, PrintViewOut } from "../client/types.gen";
import { type Answers, openApp, PRINT_ANSWERS, PRINT_SETTINGS, PRINT_VIEW } from "../testing/app";
import { page, tab } from "../testing/matchups";

beforeEach(() => {
  URL.createObjectURL = () => "blob:0";
  URL.revokeObjectURL = () => undefined;
});

function pdfResponse() {
  return new Response("%PDF", { headers: { "content-type": "application/pdf" } });
}

function answersFor(view: PrintViewOut = PRINT_VIEW, extra: Answers = {}) {
  const calls = { downloads: 0 };
  const answers: Answers = {
    ...PRINT_ANSWERS,
    "/api/decks/1/print": view,
    "/api/decks/1/pdf-preview": pdfResponse,
    "/api/decks/1/pdf": () => {
      calls.downloads += 1;
      return pdfResponse();
    },
    ...extra,
  };
  return { answers, calls };
}

const button = () => screen.findByRole("button", { name: "Download PDF" });

async function enabledButton() {
  const found = await button();
  await waitFor(() => expect(found).toBeEnabled());
  return found;
}

test.each(["deck", "matchups", "print"])("on /%s it downloads and stays there", async (tab) => {
  const { answers, calls } = answersFor();
  const { history } = openApp(`/decks/1/${tab}`, answers);
  await userEvent.click(await enabledButton());
  await waitFor(() => expect(calls.downloads).toBe(1));
  expect(history.location.pathname).toBe(`/decks/1/${tab}`);
});

test("a print setting not saved yet is saved before the download", async () => {
  const order: string[] = [];
  const { answers } = answersFor(PRINT_VIEW, {
    "/api/pdf-settings": async (request: Request) => {
      if (request.method !== "PUT") return PRINT_SETTINGS;
      const body = (await request.json()) as PdfSettingsModel;
      order.push(`save ${body.pitch}`);
      return body;
    },
    "/api/decks/1/pdf": () => {
      order.push("download");
      return pdfResponse();
    },
  });
  openApp("/decks/1/print", answers);
  await userEvent.click(await screen.findByRole("radio", { name: "Dots" }));
  await userEvent.click(await enabledButton());
  await waitFor(() => expect(order).toEqual(["save dots", "download"]));
});

test.each([
  [{ matchups: 0 }, /No matchups to print yet/],
  [{ message: "Choose a loadout first." }, /Choose a loadout first/],
])("nothing to print disables it and says why (%j)", async (change, reason) => {
  const { answers } = answersFor({ ...PRINT_VIEW, ...change });
  openApp("/decks/1/deck", answers);
  const found = await button();
  await waitFor(() => expect(found).toHaveAttribute("title", expect.stringMatching(reason)));
  expect(found).toBeDisabled();
});

test("an unreadable deck disables it with the API's reason", async () => {
  const failed: ErrorOut = { error: { code: "nothing_to_print", message: "Unreadable." } };
  const { answers } = answersFor(PRINT_VIEW, {
    "/api/decks/1/print": Response.json(failed, { status: 422 }),
  });
  openApp("/decks/1/deck", answers);
  const found = await button();
  await waitFor(() => expect(found).toHaveAttribute("title", "Unreadable."));
  expect(found).toBeDisabled();
});

test("without the PDF libraries it opens the Print tab", async () => {
  const { answers, calls } = answersFor({
    ...PRINT_VIEW,
    unavailable: "No Pango.",
    can_install: true,
  });
  const { history } = openApp("/decks/1/deck", answers);
  await userEvent.click(await enabledButton());
  expect(await screen.findByRole("button", { name: "Install PDF support" })).toBeVisible();
  expect(history.location.pathname).toBe("/decks/1/print");
  expect(calls.downloads).toBe(0);
});

test("a failed download shows its reason on the same page until dismissed", async () => {
  const failed: ErrorOut = { error: { code: "nothing_to_print", message: "It broke." } };
  const { answers } = answersFor(PRINT_VIEW, {
    "/api/decks/1/pdf": Response.json(failed, { status: 422 }),
  });
  const { history } = openApp("/decks/1/deck", answers);
  await userEvent.click(await enabledButton());
  expect(await screen.findByText("It broke.")).toBeVisible();
  expect(history.location.pathname).toBe("/decks/1/deck");
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await waitFor(() => expect(screen.queryByText("It broke.")).toBeNull());
});

test("a change sent to the app asks again what can print", async () => {
  let matchups = 0;
  const { answers } = answersFor(PRINT_VIEW, {
    "/api/decks/1/print": () => ({ ...PRINT_VIEW, matchups }),
    "/api/pdf-settings": (request: Request) => {
      if (request.method === "PUT") matchups = 1;
      return PRINT_SETTINGS;
    },
  });
  openApp("/decks/1/print", answers);
  const found = await button();
  await waitFor(() => expect(found).toHaveAttribute("title"));
  await userEvent.click(await screen.findByRole("radio", { name: "Dots" }));
  await waitFor(() => expect(found).toBeEnabled(), { timeout: 4000 });
});

/** An answer that waits until `release` is called. */
function held() {
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { gate, release: () => release() };
}

/** Long enough for a download that does not wait to have been asked for. */
const pause = () => new Promise((resolve) => setTimeout(resolve, 200));

test("a matchup edit still being saved is waited for", async () => {
  const save = held();
  const { answers, calls } = answersFor(PRINT_VIEW, {
    "/api/decks/1/matchups": tab(),
    "/api/decks/1/matchup": page("Dorinthea"),
    "/api/decks/1/matchup/note": async () => {
      await save.gate;
      return page("Dorinthea");
    },
  });
  openApp("/decks/1/matchups", answers);
  await userEvent.type(await screen.findByRole("textbox", { name: "Notes" }), "Block early");
  await userEvent.click(await enabledButton());
  await pause();
  expect(calls.downloads).toBe(0);
  save.release();
  await waitFor(() => expect(calls.downloads).toBe(1));
});

test.each([
  ["PUT", () => screen.findByRole("radio", { name: "Dots" })],
  ["DELETE", () => screen.findByRole("button", { name: "Reset to defaults" })],
])("a settings %s still running after the Print tab is left is waited for", async (sent, find) => {
  const save = held();
  let started = false;
  const { answers, calls } = answersFor(PRINT_VIEW, {
    "/api/pdf-settings": async (request: Request) => {
      if (request.method === sent) {
        started = true;
        await save.gate;
      }
      return PRINT_SETTINGS;
    },
  });
  openApp("/decks/1/print", answers);
  await userEvent.click(await find());
  const tabs = screen.getByRole("navigation", { name: "Deck pages" });
  await userEvent.click(within(tabs).getByRole("link", { name: "Deck" }));
  await waitFor(() => expect(started).toBe(true));
  await userEvent.click(await enabledButton());
  await pause();
  expect(calls.downloads).toBe(0);
  save.release();
  await waitFor(() => expect(calls.downloads).toBe(1));
});
