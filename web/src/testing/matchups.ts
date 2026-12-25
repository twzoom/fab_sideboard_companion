import type {
  EditorLineOut,
  MatchupOut,
  MatchupRowOut,
  MatchupsOut,
  PlanOut,
  SharedSwapOut,
} from "../client/types.gen";
import { gate } from "./gate";

/** Builders of the Matchups screen's answers, shared by its tests. */

export const plan = (hero: string, kind: PlanOut["kind"] = "plain", name = ""): PlanOut => ({
  hero,
  kind,
  name,
});

export const row = (hero: string, extra: Partial<MatchupRowOut> = {}): MatchupRowOut => ({
  plan: plan(hero),
  label: hero,
  status: "ready",
  reasons: [],
  turn_order: "",
  deck_size: 60,
  changes: "-",
  note: "",
  preferred: "",
  marker: "",
  covers: "",
  without_hero: false,
  flags: [],
  traits: [],
  ...extra,
});

export const tab = (extra: Partial<MatchupsOut> = {}): MatchupsOut => ({
  rows: [row("Dorinthea"), row("Fang", { deck_size: 56 })],
  not_started: [
    { hero: "Azalea", label: "Azalea", traits: [] },
    { hero: "Cindra", label: "Cindra", traits: [] },
  ],
  unreleased: [],
  message: null,
  suggested: [],
  archived: [],
  archive_notices: [],
  restore_notices: [],
  covered: [],
  archive_suggestions: [],
  deck_target: 60,
  living_legend_missing: null,
  ...extra,
});

export const line = (name: string, extra: Partial<EditorLineOut> = {}): EditorLineOut => ({
  key: { name, pitch: 1 },
  main: 3,
  side: 0,
  now: 3,
  start: 3,
  min_now: 0,
  changed: false,
  shared: "",
  ...extra,
});

export const page = (hero: string, extra: Partial<MatchupOut> = {}): MatchupOut => ({
  title: `Deck vs. ${hero}`,
  plan: plan(hero),
  label: hero,
  full_name: null,
  status: "ready",
  archived_reason: null,
  reasons: [],
  turn_order: null,
  deck_turn_default: "first",
  tag_turn_order: null,
  note: "",
  fat_deck: false,
  fat_deck_option: true,
  fabrary_name: null,
  result: {
    outs: [],
    ins: [],
    match_deck_count: 60,
    turn_order: "First (default)",
  },
  flags: { open: [], infos: [], acknowledged: [] },
  message: null,
  plans: [plan(hero)],
  preference: "",
  target: null,
  editor: {
    sideboard: [line("Side card", { main: 0, side: 1, now: 0, start: 0 })],
    main: [line("Red card"), line("Blue card")],
    equipment: [
      {
        group: "Head",
        icon: "head",
        worn: { name: "Helm", pitch: 0 },
        options: [{ name: "Spare helm", pitch: 0 }],
      },
    ],
  },
  without_hero: false,
  heroes_to_pick: [],
  deck_target: 60,
  ...extra,
});

/**
 * The server's shared swap of "Red card" (3 by default): another count is another swap with an id
 * of its own, and a swap that was replaced is refused. `answer` makes the grid it answers with, and
 * `held` keeps the answers back.
 */
export function sharedSwap(start: number, answer: (swap: SharedSwapOut) => unknown) {
  const swap = (change: number): SharedSwapOut => ({
    id: `swap${change}`,
    card: { name: "Red card", pitch: 1 },
    change,
    heroes: ["Ira", "Fang"],
    plans: [plan("Ira"), plan("Fang")],
  });
  const state = { swap: swap(start), changes: [] as number[] };
  const held = gate();
  const share = async (request: Request) => {
    const { again, change } = (await request.json()) as { again: string; change: number };
    await held.hold();
    if (again !== state.swap.id) {
      const message = "That swap is not shared any more";
      return Response.json({ error: { code: "refused", message } }, { status: 422 });
    }
    state.changes.push(change);
    state.swap = swap(change);
    return answer(state.swap);
  };
  return { state, share, held };
}
