# Handover (2026-11-14, sixth session)

The plan (`plan.md`, "Next up" line and per-task Status notes; finished milestones in `docs/plan_archive.md`) is
the source of truth; this file is the short version. The working process is the `pm-task-loop` skill
(`.claude/skills/pm-task-loop/SKILL.md`).

## Where things stand

- **M1 is complete** (owner hands-on check passed, CI green). Tasks and notes: `docs/plan_archive.md`.
- **M2 under way:** T28 (inferred tags), T29 (tag rankings), T30 (role tags, core lock, opponent tags) are done,
  reviewed, approved and pushed (main at `a22fc52`). "Next up" in plan.md reads T31 (rule model).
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
- **Rules (for T31/T34):** "−N tagged core" refused, "+N tagged core" allowed; a general rule needs at least one
  condition; a condition matches a hero with ANY listed opponent tag OR ANY listed class/talent; tag swaps use
  one count for both sides (size unchanged; size changes are add/cut rules).
- **Later:** T93 must decide with the owner whether "always goes first" matching is exact or folds case/spacing.

## Open items

- M5: "review pending" needs its own marker (syncs update `Deck.card_db_version`).
- Unconfirmed: whether Fabrary exports accented card names with accents (e.g. "Olé").
- `fetch_legality.py`'s plain client User-Agent is not yet confirmed live with a 200.
- Card data stays at v8.2.0; owner wants to revisit with the official card vault as source (plan.md Future).
- Owner rules: no real Fabrary deck links or ids in the repo (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`); no
  personal data from PDF exports.
