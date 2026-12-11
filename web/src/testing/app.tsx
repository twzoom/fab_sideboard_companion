import { createMemoryHistory } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import { App } from "../App";
import { createQueryClient } from "../api";
import { client } from "../client/client.gen";
import type { DeckOut, DeckSummaryOut, ErrorOut, IconsOut, StatusOut } from "../client/types.gen";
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
  "/api/decks/2": deckPage(IRA),
};

/** Open the app at `path` on a made-up API; `null`: the API is not running. */
export function openApp(path: string, answers: Answers | null = ANSWERS) {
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
  const history = createMemoryHistory({ initialEntries: [path] });
  const router = createAppRouter(history);
  render(<App queryClient={createQueryClient()} router={router} env="test" />);
  return { history };
}
