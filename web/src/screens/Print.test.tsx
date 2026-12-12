import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { ErrorOut, PdfSettingsModel, PrintViewOut } from "../client/types.gen";
import {
  type Answers,
  openApp,
  PRINT_ANSWERS,
  PRINT_SETTINGS,
  PRINT_STATS,
  PRINT_VIEW,
} from "../testing/app";

const created: string[] = [];
const revoked: string[] = [];

beforeEach(() => {
  created.length = 0;
  revoked.length = 0;
  URL.createObjectURL = () => {
    const url = `blob:${created.length}`;
    created.push(url);
    return url;
  };
  URL.revokeObjectURL = (url) => void revoked.push(url);
});

afterEach(() => vi.restoreAllMocks());

interface Calls {
  previews: PdfSettingsModel[];
  saves: PdfSettingsModel[];
  downloads: number;
}

function printAnswers(view: PrintViewOut = PRINT_VIEW, extra: Answers = {}) {
  const calls: Calls = { previews: [], saves: [], downloads: 0 };
  const answers: Answers = {
    ...PRINT_ANSWERS,
    "/api/decks/1/print": view,
    "/api/pdf-settings": async (request: Request) => {
      if (request.method === "PUT") {
        const body = (await request.json()) as PdfSettingsModel;
        calls.saves.push(body);
        return body;
      }
      return PRINT_SETTINGS;
    },
    "/api/decks/1/pdf-preview": async (request: Request) => {
      calls.previews.push((await request.json()) as PdfSettingsModel);
      return new Response("%PDF", { headers: { "content-type": "application/pdf" } });
    },
    "/api/decks/1/pdf": () => {
      calls.downloads += 1;
      return new Response("%PDF", { headers: { "content-type": "application/pdf" } });
    },
    ...extra,
  };
  return { answers, calls };
}

const SLOW = { timeout: 4000 };

test("shows the saved settings, the counts and the preview", async () => {
  const { answers, calls } = printAnswers();
  openApp("/decks/1/print", answers);
  expect(
    await screen.findByText("3 matchups print (1 Needs attention), 2 archived."),
  ).toBeVisible();
  expect(screen.getByLabelText("Font size (pt)")).toHaveValue("8");
  expect(screen.getByLabelText("Columns")).toHaveValue("3");
  expect(screen.getByLabelText("Margins (mm)")).toHaveValue("10");
  expect(screen.getByRole("radio", { name: "Letter" })).toBeChecked();
  expect(screen.getByRole("radio", { name: "Words" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Note" })).toBeChecked();
  expect(screen.getByRole("switch", { name: "Print NEEDS ATTENTION" })).toBeChecked();
  expect(await screen.findByText("attack")).toBeVisible();
  expect(await screen.findByTitle("PDF preview")).toHaveAttribute("src", "blob:0");
  expect(calls.previews).toEqual([PRINT_SETTINGS]);
});

test("a change is previewed and saved after the last one, the old preview released", async () => {
  const { answers, calls } = printAnswers();
  openApp("/decks/1/print", answers);
  await screen.findByTitle("PDF preview");
  await userEvent.click(screen.getByRole("radio", { name: "Number" }));
  await userEvent.click(screen.getByRole("radio", { name: "A4" }));
  await waitFor(() => expect(calls.saves).toHaveLength(1), SLOW);
  const expected = { ...PRINT_SETTINGS, pitch: "number", page_size: "a4" };
  expect(calls.saves[0]).toEqual(expected);
  await waitFor(() => expect(calls.previews.at(-1)).toEqual(expected), SLOW);
  await waitFor(
    () => expect(screen.getByTitle("PDF preview")).toHaveAttribute("src", "blob:1"),
    SLOW,
  );
  expect(revoked).toEqual(["blob:0"]);
  // Two quick changes made one preview, not two.
  expect(calls.previews).toHaveLength(2);
});

test("Reset to defaults shows the defaults the API gives", async () => {
  const reset = { ...PRINT_SETTINGS, columns: 3 };
  const { answers } = printAnswers(PRINT_VIEW, {
    "/api/pdf-settings": (request: Request) =>
      request.method === "DELETE" ? reset : { ...PRINT_SETTINGS, columns: 2 },
  });
  openApp("/decks/1/print", answers);
  expect(await screen.findByLabelText("Columns")).toHaveValue("2");
  await userEvent.click(screen.getByRole("button", { name: "Reset to defaults" }));
  await waitFor(() => expect(screen.getByLabelText("Columns")).toHaveValue("3"));
});

test("missing PDF libraries are reported with the fix and nothing is previewed", async () => {
  const { answers, calls } = printAnswers({
    ...PRINT_VIEW,
    unavailable: "WeasyPrint couldn't load Pango. Use Install PDF support.",
  });
  openApp("/decks/1/print", answers);
  expect(await screen.findByText(/Use Install PDF support/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Download PDF" })).toBeDisabled();
  expect(calls.previews).toEqual([]);
});

test("a deck with nothing to print says so and can't be downloaded", async () => {
  const { answers } = printAnswers({ ...PRINT_VIEW, matchups: 0, archived: 0 });
  openApp("/decks/1/print", answers);
  expect(await screen.findByText(/No matchups to print yet/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Download PDF" })).toBeDisabled();
});

test("a preview that fails shows the API's reason", async () => {
  const failed: ErrorOut = { error: { code: "nothing_to_print", message: "Nothing to print." } };
  const { answers } = printAnswers(PRINT_VIEW, {
    "/api/decks/1/pdf-preview": Response.json(failed, { status: 422 }),
  });
  openApp("/decks/1/print", answers);
  expect(await screen.findByText("Nothing to print.")).toBeVisible();
});

test("Download PDF saves a pending change first, then downloads", async () => {
  const { answers, calls } = printAnswers();
  openApp("/decks/1/print", answers);
  await screen.findByTitle("PDF preview");
  await userEvent.click(screen.getByRole("radio", { name: "Dots" }));
  await userEvent.click(screen.getByRole("button", { name: "Download PDF" }));
  await waitFor(() => expect(calls.downloads).toBe(1));
  expect(calls.saves).toEqual([{ ...PRINT_SETTINGS, pitch: "dots" }]);
});

test("a download asked for elsewhere happens once and leaves the address", async () => {
  const { answers, calls } = printAnswers();
  const { history } = openApp("/decks/1/print?download=true", answers);
  await waitFor(() => expect(calls.downloads).toBe(1), SLOW);
  await waitFor(() => expect(history.location.search).toBe(""));
  await screen.findByTitle("PDF preview");
  expect(calls.downloads).toBe(1);
});

test("a download asked for is dropped when the PDF can't be made", async () => {
  const failed: ErrorOut = { error: { code: "nothing_to_print", message: "Nothing to print." } };
  const { answers, calls } = printAnswers(PRINT_VIEW, {
    "/api/decks/1/pdf-preview": Response.json(failed, { status: 422 }),
  });
  const { history } = openApp("/decks/1/print?download=true", answers);
  expect(await screen.findByText("Nothing to print.")).toBeVisible();
  await waitFor(() => expect(history.location.search).toBe(""));
  expect(calls.downloads).toBe(0);
});

test("a change to the statistics list asks for a new preview", async () => {
  const { answers, calls } = printAnswers(PRINT_VIEW, {
    "/api/decks/1/pdf-stats": (request: Request) =>
      request.method === "POST"
        ? {
            ...PRINT_STATS,
            rows: [
              ...PRINT_STATS.rows,
              { ...PRINT_STATS.rows[0], tag: "kw:go-again", label: "go again" },
            ],
          }
        : PRINT_STATS,
  });
  openApp("/decks/1/print", answers);
  await screen.findByTitle("PDF preview");
  expect(calls.previews).toHaveLength(1);
  await userEvent.click(await screen.findByPlaceholderText("Add a statistic…"));
  await userEvent.click(await screen.findByText("go again (kw:go-again) · 4 cards"));
  await waitFor(() => expect(calls.previews).toHaveLength(2), SLOW);
});

test("a failed save does not stop the next one or the download", async () => {
  let puts = 0;
  const { answers, calls } = printAnswers(PRINT_VIEW, {
    "/api/pdf-settings": (request: Request) => {
      if (request.method !== "PUT") return PRINT_SETTINGS;
      puts += 1;
      if (puts === 1) throw new TypeError("fetch failed");
      return PRINT_SETTINGS;
    },
  });
  openApp("/decks/1/print", answers);
  await screen.findByTitle("PDF preview");
  await userEvent.click(screen.getByRole("radio", { name: "Dots" }));
  expect(await screen.findByText(/does not answer/, undefined, SLOW)).toBeVisible();
  await userEvent.click(screen.getByRole("radio", { name: "A4" }));
  await userEvent.click(screen.getByRole("button", { name: "Download PDF" }));
  await waitFor(() => expect(calls.downloads).toBe(1));
  expect(puts).toBe(2);
});

test("typing a number slowly sends only values inside the range", async () => {
  const { answers, calls } = printAnswers();
  openApp("/decks/1/print", answers);
  await screen.findByTitle("PDF preview");
  const font = screen.getByLabelText("Font size (pt)");
  await userEvent.clear(font);
  await userEvent.type(font, "1");
  await new Promise((resolve) => setTimeout(resolve, 800));
  await userEvent.type(font, "2");
  await waitFor(() => expect(calls.saves.at(-1)?.font_pt).toBe(12), SLOW);
  expect(calls.saves.every((saved) => saved.font_pt >= 4)).toBe(true);
  expect(calls.previews.every((sent) => sent.font_pt >= 4)).toBe(true);
}, 15000);

test("a download asked for is dropped when the PDF libraries are missing", async () => {
  const { answers, calls } = printAnswers({ ...PRINT_VIEW, unavailable: "No Pango." });
  const { history } = openApp("/decks/1/print?download=true", answers);
  expect(await screen.findByText("No Pango.")).toBeVisible();
  await waitFor(() => expect(history.location.search).toBe(""));
  expect(calls.downloads).toBe(0);
});

test("missing PDF libraries on Windows are installed from the page", async () => {
  let installed = false;
  const { answers } = printAnswers(
    { ...PRINT_VIEW, unavailable: "No Pango.", can_install: true },
    {
      "/api/decks/1/print": () => ({
        ...PRINT_VIEW,
        unavailable: installed ? null : "No Pango.",
        can_install: true,
      }),
      "/api/pdf-support/install": () => {
        installed = true;
        return { installed: true, message: "" };
      },
      "/api/card-data/progress": {
        running: true,
        job: "pdf_support",
        stage: "Installing PDF support: Pango install",
        step: 4,
        total: 4,
      },
    },
  );
  openApp("/decks/1/print", answers);
  await userEvent.click(await screen.findByRole("button", { name: "Install PDF support" }));
  await waitFor(() => expect(screen.queryByText("No Pango.")).toBeNull());
  expect(screen.queryByRole("button", { name: "Install PDF support" })).toBeNull();
});

test("a failed install says why", async () => {
  const { answers } = printAnswers(
    { ...PRINT_VIEW, unavailable: "No Pango.", can_install: true },
    {
      "/api/pdf-support/install": { installed: false, message: "The download failed." },
      "/api/card-data/progress": {
        running: false,
        job: null,
        stage: null,
        step: null,
        total: null,
      },
    },
  );
  openApp("/decks/1/print", answers);
  await userEvent.click(await screen.findByRole("button", { name: "Install PDF support" }));
  expect(await screen.findByText("The download failed.")).toBeVisible();
});
