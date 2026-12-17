import { createMemoryHistory, type RouterHistory } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import { App } from "../App";
import { createQueryClient } from "../api";
import { client } from "../client/client.gen";
import type {
  DeckOut,
  DeckSummaryOut,
  EditOut,
  ErrorOut,
  IconsOut,
  PdfSettingsModel,
  PrintViewOut,
  StatsOut,
  StatusOut,
  TagsOut,
} from "../client/types.gen";
import { createAppRouter } from "../router";

export const STATUS: StatusOut = {
  database: "library",
  path: "library.db",
  note: null,
  backup: null,
  card_data: "vault-test",
  problem: null,
};

export const ICONS: IconsOut = {
  view_box: "0 0 512 512",
  paths: { head: "M0 0h10v10z", unknown: "M0 0h5v5z" },
  fallback: "unknown",
  credit: "credit",
};

export const FANG: DeckSummaryOut = {
  deck_id: 1,
  name: "Fang aggro",
  hero: "Fang, Dracai of Blades",
  format: "CC",
  modified: "today",
  review_pending: false,
  pitch_counts: [0, 3, 2, 1, 0, 0],
};

export const IRA: DeckSummaryOut = {
  ...FANG,
  deck_id: 2,
  name: "Blitz Ira",
  hero: "Ira, Crimson Haze",
  format: "SAGE",
  review_pending: true,
};

export function deckPage(summary: DeckSummaryOut): DeckOut {
  return {
    ...summary,
    link: null,
    fabrary_name: null,
    turn_order: "",
    card_db_version: "vault-test",
    split_mode: "detected" as DeckOut["split_mode"],
    metrics: [],
    flags: [],
    zones: [
      {
        label: "Main",
        total: 5,
        lines: [
          { count: 3, key: { name: "Red card", pitch: 1 }, icon: "" },
          { count: 2, key: { name: "Pitchless card", pitch: 0 }, icon: "" },
        ],
      },
    ],
    loadout_pick: null,
    problem: null,
  };
}

/** The Deck screen's edit of the saved deck: three red cards in main, one pitchless. */
export function editPage(deckId = 1): EditOut {
  return {
    draft: null,
    deck_id: deckId,
    hero: "Fang, Dracai of Blades",
    rows: [
      { key: { name: "Red card", pitch: 1 }, total: 3, side: 0, main: 3, differs: false },
      { key: { name: "Pitchless card", pitch: 0 }, total: 2, side: 1, main: 1, differs: false },
    ],
    main: 4,
    side: 1,
    metrics: [],
    equipment: {
      rows: [
        {
          group: "Head",
          chips: [
            {
              key: { name: "Helm", pitch: 0 },
              icon: "head",
              worn: true,
              number: 0,
              note: "",
              reason: "",
              left: 0,
              waits: "",
            },
          ],
          pending: false,
          leave_empty: "",
          left_empty: false,
        },
      ],
      open_titles: [],
    },
    dirty: false,
    can_save: false,
    locked: false,
    notice: null,
    missing: [],
    problems: [],
    left_out: [],
  };
}

export const TAGS: TagsOut = {
  rows: [
    {
      key: { name: "Red card", pitch: 1 },
      main: 3,
      side: 0,
      core: false,
      roles: ["ally"],
      inferred: ["type:attack"],
    },
    {
      key: { name: "Pitchless card", pitch: 0 },
      main: 1,
      side: 1,
      core: true,
      roles: [],
      inferred: [],
    },
  ],
  role_options: ["ally"],
  options: [{ tag: "ally", kind: "role", cards: 1, label: "ally · role · 1 card" }],
  rankings: [
    {
      tag: "ally",
      rows: [
        { position: 1, key: { name: "Red card", pitch: 1 }, main: 3, side: 0, locked: false },
        { position: 2, key: { name: "Other", pitch: 2 }, main: 1, side: 0, locked: false },
      ],
    },
  ],
};

/**
 * The API's answers by path; a path not named is a 404 in the API's error shape. A
 * function answers a request itself: a `Response`, or the body of a 200.
 */
export type Answers = Record<string, unknown>;

export const ANSWERS: Answers = {
  "/api/status": STATUS,
  "/api/icons": ICONS,
  "/api/decks": [FANG, IRA],
  "/api/decks/1": deckPage(FANG),
  "/api/decks/1/edit": editPage(),
  "/api/decks/1/tags": TAGS,
  "/api/decks/2": deckPage(IRA),
};

export const PRINT_SETTINGS: PdfSettingsModel = {
  font_pt: 8,
  columns: 3,
  margin_mm: 10,
  page_size: "letter",
  fields: ["turn_order", "deck_size", "cards", "equipment", "note"],
  pitch: "text",
  needs_attention: true,
  footer: true,
};

export const PRINT_VIEW: PrintViewOut = {
  deck_name: "Fang aggro",
  matchups: 3,
  needs_attention: 1,
  archived: 2,
  message: null,
  unavailable: null,
  can_install: false,
};

export const PRINT_STATS: StatsOut = {
  rows: [
    {
      tag: "type:attack",
      label: "attack",
      chip: "type:attack",
      total: false,
      vanished: false,
      captions: [],
    },
  ],
  options: [{ tag: "kw:go-again", text: "go again (kw:go-again) · 4 cards" }],
};

/** The Print tab's answers: the PDF is a stand-in file. */
export const PRINT_ANSWERS: Answers = {
  ...ANSWERS,
  "/api/pdf-settings": PRINT_SETTINGS,
  "/api/decks/1/print": PRINT_VIEW,
  "/api/decks/1/pdf-stats": PRINT_STATS,
  "/api/decks/1/pdf-preview": () =>
    new Response("%PDF", { headers: { "content-type": "application/pdf" } }),
  "/api/decks/1/pdf": () =>
    new Response("%PDF", { headers: { "content-type": "application/pdf" } }),
};

/**
 * Open the app at `path` on a made-up API; `null`: the API is not running. The memory
 * history doesn't ask a blocker on Back: pass a browser history to test that.
 */
export function openApp(
  path: string,
  answers: Answers | null = ANSWERS,
  history: RouterHistory = createMemoryHistory({ initialEntries: [path] }),
) {
  client.setConfig({
    fetch: async (request) => {
      if (answers === null) throw new TypeError("fetch failed");
      const { pathname } = new URL((request as Request).url);
      const found = answers[pathname];
      const body = typeof found === "function" ? await found(request) : found;
      if (body instanceof Response) return body;
      const missing: ErrorOut = { error: { code: "deck_not_found", message: "No such deck." } };
      return Response.json(body ?? missing, { status: body === undefined ? 404 : 200 });
    },
  });
  const router = createAppRouter(history);
  const view = render(<App queryClient={createQueryClient()} router={router} env="test" />);
  return { history, unmount: view.unmount };
}
