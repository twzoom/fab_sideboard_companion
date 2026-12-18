import type {
  EditorLineOut,
  MatchupOut,
  MatchupRowOut,
  MatchupsOut,
  PlanOut,
} from "../client/types.gen";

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
