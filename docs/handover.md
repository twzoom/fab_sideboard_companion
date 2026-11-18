# Handover (2026-11-18, eighth session)

The plan (`docs/plan.md`, "Next up" line and per-task Status notes; finished milestones in `docs/plan_archive.md`) is
the source of truth; this file is the short version. The working process is the `pm-task-loop` skill
(`.claude/skills/pm-task-loop/SKILL.md`).

## Where things stand

- **M1 is complete** (owner hands-on check passed, CI green). Tasks and notes: `docs/plan_archive.md`.
- **M2 under way:** T28 (inferred tags), T29 (tag rankings), T30 (role tags, core lock, opponent tags) and T31 (rule
  model, `domain/rules.py`) are done, reviewed, approved and pushed (T28 to T31b are merged to main).
- **T31a** (card data from the official card vault CSV) and **T31b** (legality from LSS's policy pages) are done
  and merged.
- **T32** (matchup model `domain/matchup.py`, plus `RulePair` in `domain/rules.py`) is done and merged (PR #2).
- **T32a** (registration PDF: denser matchup grid with three columns, color word glued to a name) is done and
  merged (PR #3). T32b–T32d (PDF without matchups keeps the split, export names, real registration PDF cases) were
  added from owner decisions of 2026-11-17/18. "Next up" in docs/plan.md reads T32b; start only when the owner
  says go.
- **T32d's export list** (seven class-matching decks: Zyggy, Levia, α-01, Gravy, Puffin, Marlynn, Zen; file names,
  export options, cards and matchups per deck) is in the T32d entry (plan PR #4). T32d waits on the owner's
  re-exports; the owner says where the files are.
- Running the app for checks: `uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py -- --test-db`
  (or the PyCharm "Run (Test DB)" config).

## Owner decisions this session (details in the T28–T30 Status notes, spec "Tags", T31 task text)

- **Inferred tags (`engine/tags.py`):** `pitch:N` (0 white, 4 purple), `cost:N` / `power:N` only when set,
  `defense:none` for no, variable (`*`) or 0 block (never `defense:0`), `class:` / `talent:`, `kw:` with numbered
  keywords in both forms (`kw:ward`, `kw:ward-4`). Dropped keyword entries: Specialization, Essence pieces,
  stray type words, Legendary. `type:` is an allowlist (card types + equipment slots) plus hero monikers from
  `named_heroes` (arakni, scurv, puffin); weapon kinds, 1h/2h, other subtypes, generic, young and set names are
  dropped. A slow test fails on any new type word after a card-data bump: decide it with the owner.
- **Rankings (`domain/tags.py`):** first fill and new joiners alphabetical (name, then pitch) at the bottom; a card
  that leaves and returns counts as new.
- **Role / opponent tags:** stored exactly as typed (outer whitespace trimmed); `core` reserved in any case;
  role tags that look like inferred tags (`kw:…`, case-insensitive, PM call) refused; opponent tags are a separate
  vocabulary. Role tags and locks on cards that leave the decklist are kept.
- **Rules (T31, details in its Status):** "−N tagged core" refused in any case, "+N tagged core" allowed; the
  same tag on both sides of a tag swap is allowed; a general rule needs at least one condition; a condition
  matches a hero with ANY listed opponent tag OR ANY listed class/talent, Essence included; tag swaps use one
  count for both sides; rules have an optional name (≤ 60 chars); order is `Rule.priority` only (T32 stores no
  ordered rule ids). Loadout actions: `ZoneChange` (item or empty), `HandsChange` (full hands setup),
  `ModularChange` (wear/remove; placed like the default loadout, flag if no free zone).
- **Fabrary matchup import (T51 text):** equipment lines change the matchup's equipment pool, not what is worn;
  for a slot with several candidates the added item wins, then the default's choice, else ask per matchup.
- **Matchup (T32, 2026-11-17):** stacking acknowledgments are deck-wide (a deck-level set of `RulePair`s) and never
  lapse on edits (until a rule of the pair is deleted or the user withdraws it); notes are stored exactly as typed (only
  `""` counts as a missing short note).
- **Spelling (2026-11-18):** American spelling across the project (color, gray, ...); T32e switches the existing
  docs, messages and comments.
- **Fabrary exports (2026-11-17/18):** Fabrary's "Copy card list" is the **card list txt** and "Print registration
  sheet" the **decklist registration pdf** in docs, UI and messages; code names stay (T32c). The PDF's options:
  matchups on/off, pitch as colors (dots), denser matchup grid; it is always A4. A PDF without matchups keeps
  the last split on a sync (T32b). An off-class card in a card list still imports (the deck shows the card-pool
  error; Fabrary itself forbids them). Real exports may be committed once re-exported with the profile name, GEM
  ID and pronouns blank, guarded by a privacy test (T32d).
- **Open for T32d:** a card name printed as an image on a matchup change line (Riches of Trōpal-Dhani, Twelve
  Petal Kāṣāya) is unseen and fails today; T32d reads it like a sheet image once the real export shows it.
- **Open question:** should notes ever refuse control characters such as NUL? Revisit at T55/T59.
- **Open for T35 (ask the owner then):** does a protected modular item also protect the zone it lands in?
- **Later:** T93 must decide with the owner whether "always goes first" matching is exact or folds case/spacing.

## Open items

- M5: "review pending" needs its own marker (syncs update `Deck.card_db_version`).
- Card names now match loosely when unique (T31a), so accents in Fabrary exports (e.g. "Olé") no longer matter.
- Card data comes from the official card vault CSV since T31a (downloaded at setup, `docs/card_data.md`); since
  T31b the same fetch builds legality, bans and release dates from LSS's policy pages and the vault's products
  list (`legality.json`); the committed vault snapshot is gone.
- Owner rules: no real Fabrary deck links or ids in the repo (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`); no
  personal data from PDF exports.
