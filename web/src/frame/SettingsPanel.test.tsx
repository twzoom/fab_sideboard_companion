import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type {
  AboutOut,
  AliasesOut,
  AliasRowOut,
  CardDataOut,
  FetchOutcomeOut,
  SettingsModel,
} from "../client/types.gen";
import { ANSWERS, type Answers, openApp } from "../testing/app";
import { gate } from "../testing/gate";

const SETTINGS: SettingsModel = {
  show_unreleased: true,
  auto_archive: false,
  pitch_warning_enabled: true,
  red: { enabled: false, threshold: 1 },
  yellow: { enabled: false, threshold: 1 },
  blue: { enabled: true, threshold: 2 },
};

const DORI: AliasRowOut = {
  hero: "Dorinthea Ironsong",
  aliases: ["Dori", "Dorinthea I"],
  selected: "Dori",
  in_card_data: true,
};

const ALIASES: AliasesOut = {
  rows: [DORI],
  options: ["Dorinthea Ironsong", "Fang, Dracai of Blades"],
};

const SUMMARY: CardDataOut = {
  version: "vault-2",
  summary: {
    heading: "Card data updated",
    caption: "vault-1 → vault-2",
    new_heroes: { shown: ["Azalea · CC"], rest: [] },
    changes: { shown: [], rest: [] },
    lifecycle: { shown: [], rest: [] },
    flagged: [{ deck_id: 1, name: "Fang aggro", lines: { shown: ["Error: x"], rest: [] } }],
    unflagged: null,
    notes: [],
  },
};

const ABOUT: AboutOut = {
  notice: "FaB Sideboard Companion is in no way affiliated with Legend Story Studios.",
  art_credit: "Hero art (c) Legend Story Studios and its artists.",
  credit: "Icons from [game-icons.net](https://game-icons.net), recolored.",
};

interface Calls {
  saves: SettingsModel[];
  added: unknown[];
  selected: unknown[];
  removed: unknown[];
  updates: number;
  dismissed: number;
}

function settingsAnswers(overrides: Answers = {}) {
  const calls: Calls = {
    saves: [],
    added: [],
    selected: [],
    removed: [],
    updates: 0,
    dismissed: 0,
  };
  let aliases = ALIASES;
  const answers: Answers = {
    ...ANSWERS,
    "/api/about": ABOUT,
    "/api/settings": async (request: Request) => {
      if (request.method === "PUT") {
        const body = (await request.json()) as SettingsModel;
        calls.saves.push(body);
        return body;
      }
      return SETTINGS;
    },
    "/api/aliases": async (request: Request) => {
      if (request.method === "POST") {
        const body = (await request.json()) as { hero: string; alias: string };
        calls.added.push(body);
      }
      if (request.method === "DELETE") {
        const params = new URL(request.url).searchParams;
        calls.removed.push({ hero: params.get("hero"), alias: params.get("alias") });
      }
      return aliases;
    },
    "/api/aliases/selected": async (request: Request) => {
      const body = (await request.json()) as { hero: string; alias: string | null };
      calls.selected.push(body);
      aliases = { ...aliases, rows: [{ ...DORI, selected: body.alias }] };
      return aliases;
    },
    "/api/card-data": { version: "vault-1", summary: null } satisfies CardDataOut,
    "/api/card-data/update": () => {
      calls.updates += 1;
      return { status: "updated", version: "vault-2", message: "" } satisfies FetchOutcomeOut;
    },
    "/api/card-data/quiet": { lines: null },
    "/api/card-data/dismiss": () => {
      calls.dismissed += 1;
      return new Response(null, { status: 204 });
    },
    ...overrides,
  };
  return { answers, calls };
}

async function openSettings() {
  await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
  return await screen.findByRole("dialog", { name: "Settings" });
}

test("shows the stored settings and saves a change at once", async () => {
  const { answers, calls } = settingsAnswers();
  openApp("/decks", answers);
  const panel = await openSettings();
  const unreleased = await within(panel).findByRole("switch", { name: /Show unreleased/ });
  expect(unreleased).toBeChecked();
  expect(within(panel).getByRole("switch", { name: /Archive illegal/ })).not.toBeChecked();
  expect(within(panel).getByRole("textbox", { name: "Blue threshold (cards)" })).toHaveValue("2");
  await userEvent.click(within(panel).getByRole("switch", { name: /Archive illegal/ }));
  await waitFor(() => expect(calls.saves).toEqual([{ ...SETTINGS, auto_archive: true }]));
});

test("a changed threshold is saved and an empty one is not", async () => {
  const { answers, calls } = settingsAnswers();
  openApp("/decks", answers);
  const panel = await openSettings();
  const red = await within(panel).findByRole("textbox", { name: "Red threshold (cards)" });
  await userEvent.clear(red);
  await userEvent.type(red, "4");
  await waitFor(() => expect(calls.saves.at(-1)?.red).toEqual({ enabled: false, threshold: 4 }));
  expect(calls.saves.every((save) => save.red.threshold >= 1)).toBe(true);
});

test("adds an alias", async () => {
  const { answers, calls } = settingsAnswers();
  openApp("/decks", answers);
  const panel = await openSettings();
  expect(await within(panel).findByRole("checkbox", { name: /Show Dori as/ })).toBeVisible();
  await userEvent.click(within(panel).getByRole("combobox", { name: "Hero" }));
  await userEvent.click(await screen.findByRole("option", { name: "Fang, Dracai of Blades" }));
  await userEvent.type(within(panel).getByRole("textbox", { name: "Alias" }), "Fang");
  await userEvent.click(within(panel).getByRole("button", { name: "Add" }));
  await waitFor(() =>
    expect(calls.added).toEqual([{ hero: "Fang, Dracai of Blades", alias: "Fang" }]),
  );
});

test("selects, unselects and removes an alias, each saving at once", async () => {
  const { answers, calls } = settingsAnswers();
  openApp("/decks", answers);
  const panel = await openSettings();
  const second = await within(panel).findByRole("checkbox", {
    name: "Show Dorinthea I as the name of Dorinthea Ironsong",
  });
  const first = within(panel).getByRole("checkbox", {
    name: "Show Dori as the name of Dorinthea Ironsong",
  });
  expect(first).toBeChecked();
  expect(second).not.toBeChecked();
  await userEvent.click(second);
  await waitFor(() =>
    expect(calls.selected).toEqual([{ hero: "Dorinthea Ironsong", alias: "Dorinthea I" }]),
  );
  await userEvent.click(second);
  await waitFor(() =>
    expect(calls.selected.at(-1)).toEqual({ hero: "Dorinthea Ironsong", alias: null }),
  );
  await userEvent.click(
    within(panel).getByRole("button", { name: "Remove Dori from Dorinthea Ironsong" }),
  );
  await waitFor(() =>
    expect(calls.removed).toEqual([{ hero: "Dorinthea Ironsong", alias: "Dori" }]),
  );
});

test("a refused alias shows the API's message", async () => {
  const { answers } = settingsAnswers({
    "/api/aliases": async (request: Request) =>
      request.method === "POST"
        ? Response.json(
            { error: { code: "refused", message: "An alias must not be empty." } },
            { status: 422 },
          )
        : ALIASES,
  });
  openApp("/decks", answers);
  const panel = await openSettings();
  await userEvent.click(await within(panel).findByRole("combobox", { name: "Hero" }));
  await userEvent.click(await screen.findByRole("option", { name: "Fang, Dracai of Blades" }));
  await userEvent.click(within(panel).getByRole("button", { name: "Add" }));
  expect(await within(panel).findByText("An alias must not be empty.")).toBeVisible();
});

test("the update shows its progress, then the summary until it is dismissed", async () => {
  let release: (() => void) | undefined;
  let pending = false;
  const { answers, calls } = settingsAnswers({
    "/api/card-data/update": async () => {
      await new Promise<void>((resolve) => {
        release = resolve;
      });
      pending = true;
      return { status: "updated", version: "vault-2", message: "" };
    },
    "/api/card-data": () => (pending ? SUMMARY : { version: "vault-1", summary: null }),
    "/api/card-data/quiet": () => ({ lines: null }),
  });
  openApp("/decks", answers);
  const panel = await openSettings();
  await userEvent.click(await within(panel).findByRole("button", { name: "Update card data" }));
  expect(await within(panel).findByText(/takes a minute or two/)).toBeVisible();
  release?.();
  expect(await within(panel).findByText("Card data updated")).toBeVisible();
  expect(within(panel).getByText("Azalea · CC")).toBeVisible();
  expect(within(panel).getByRole("link", { name: "Open Fang aggro" })).toBeVisible();
  pending = false;
  await userEvent.click(within(panel).getByRole("button", { name: "Dismiss" }));
  await waitFor(() => expect(calls.dismissed).toBe(1));
  await waitFor(() => expect(within(panel).queryByText("Card data updated")).toBeNull());
});

test("a quiet update shows its short message", async () => {
  const { answers } = settingsAnswers({
    "/api/card-data/quiet": {
      lines: ["Card data updated", "now vault-2", "1 new hero"],
    },
  });
  openApp("/decks", answers);
  const panel = await openSettings();
  await userEvent.click(await within(panel).findByRole("button", { name: "Update card data" }));
  expect(await within(panel).findByText("now vault-2")).toBeVisible();
});

test("a failed update shows the reason", async () => {
  const { answers } = settingsAnswers({
    "/api/card-data/update": {
      status: "failed",
      version: "vault-1",
      message: "The card data could not be updated: no network.",
    },
  });
  openApp("/decks", answers);
  const panel = await openSettings();
  await userEvent.click(await within(panel).findByRole("button", { name: "Update card data" }));
  expect(await within(panel).findByText(/no network/)).toBeVisible();
});

test("About shows the notice word for word and the credit as a link", async () => {
  const { answers } = settingsAnswers();
  openApp("/decks", answers);
  await userEvent.click(await screen.findByRole("button", { name: "About" }));
  const dialog = await screen.findByRole("dialog", { name: "About" });
  expect(await within(dialog).findByText(ABOUT.notice)).toBeVisible();
  expect(within(dialog).getByText(ABOUT.art_credit)).toBeVisible();
  expect(within(dialog).getByRole("link", { name: "game-icons.net" })).toHaveAttribute(
    "href",
    "https://game-icons.net",
  );
  expect(within(dialog).queryByRole("img")).toBeNull();
});

test("a saved setting refetches what is behind the panel", async () => {
  let decks = 0;
  const { answers } = settingsAnswers({
    "/api/decks": () => {
      decks += 1;
      return ANSWERS["/api/decks"];
    },
  });
  openApp("/decks", answers);
  const panel = await openSettings();
  await waitFor(() => expect(decks).toBeGreaterThan(0));
  const before = decks;
  await userEvent.click(await within(panel).findByRole("switch", { name: /Show unreleased/ }));
  await waitFor(() => expect(decks).toBeGreaterThan(before));
});

test("the color scheme follows the system until chosen, and is remembered", async () => {
  const { answers } = settingsAnswers();
  openApp("/decks", answers);
  const panel = await openSettings();
  expect(within(panel).getByRole("radio", { name: "System" })).toBeChecked();
  await userEvent.click(within(panel).getByText("Light"));
  expect(document.documentElement).toHaveAttribute("data-mantine-color-scheme", "light");
  expect(localStorage.getItem("mantine-color-scheme-value")).toBe("light");
});

test("a quick second change waits for the first save and is not lost", async () => {
  let stored = SETTINGS;
  const saves: SettingsModel[] = [];
  const answer: (() => void)[] = [];
  const { answers } = settingsAnswers({
    "/api/settings": async (request: Request) => {
      if (request.method !== "PUT") return stored;
      const body = (await request.json()) as SettingsModel;
      saves.push(body);
      await new Promise<void>((resolve) => answer.push(resolve));
      stored = body;
      return body;
    },
  });
  openApp("/decks", answers);
  const panel = await openSettings();
  const archive = await within(panel).findByRole("switch", { name: /Archive illegal/ });
  const unreleased = within(panel).getByRole("switch", { name: /Show unreleased/ });
  await userEvent.click(archive);
  await userEvent.click(unreleased);
  expect(saves).toEqual([{ ...SETTINGS, auto_archive: true }]);
  answer[0]?.();
  await waitFor(() => expect(saves).toHaveLength(2));
  expect(saves[1]).toEqual({ ...SETTINGS, auto_archive: true, show_unreleased: false });
  expect(unreleased).not.toBeChecked();
  answer[1]?.();
  await waitFor(() => expect(stored).toEqual(saves[1]));
  expect(archive).toBeChecked();
  expect(unreleased).not.toBeChecked();
});

test("a change made while the saved settings are fetched is kept", async () => {
  let stored = SETTINGS;
  const saves: SettingsModel[] = [];
  const reads = gate();
  const writes = gate();
  const { answers } = settingsAnswers({
    "/api/settings": async (request: Request) => {
      if (request.method === "PUT") {
        const body = (await request.json()) as SettingsModel;
        saves.push(body);
        if (saves.length > 1) await writes.hold();
        stored = body;
        return body;
      }
      const answer = stored;
      if (saves.length > 0) await reads.hold();
      return answer;
    },
  });
  openApp("/decks", answers);
  const panel = await openSettings();
  const archive = await within(panel).findByRole("switch", { name: /Archive illegal/ });
  const unreleased = within(panel).getByRole("switch", { name: /Show unreleased/ });
  const pitch = within(panel).getByRole("switch", { name: /Note pitch count/ });
  await userEvent.click(archive);
  await waitFor(() => expect(stored.auto_archive).toBe(true));
  // The settings are being fetched after the first save.
  await userEvent.click(unreleased);
  await reads.next();
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(unreleased).not.toBeChecked();
  await userEvent.click(pitch);
  await writes.next();
  await writes.next();
  await waitFor(() => expect(saves).toHaveLength(3));
  expect(saves[2]).toEqual({
    ...SETTINGS,
    auto_archive: true,
    show_unreleased: false,
    pitch_warning_enabled: false,
  });
});
