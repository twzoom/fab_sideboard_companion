# Handover (2026-11-14, fifth session)

The plan (`plan.md`, "Next up" line and per-task Status notes) is the source of truth; this file is the short
version. The working process is the `pm-task-loop` skill (`.claude/skills/pm-task-loop/SKILL.md`).

## Where things stand

- **T27 is built, reviewed, approved and pushed** (main at `d73fd01`). Owner's instruction: **pause after T27; do
  not start T28** until the owner says so. "Next up" in plan.md reads T28.
- **M1 closes with the owner's hands-on check**, still pending. Start the app with
  `uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py -- --test-db` (or the PyCharm
  "Run (Test DB)" config) and import real exports: text, PDF, both, `.txt` upload, re-sync ("No changes" and an
  edited export with a split edit), the 2 MB message, pitch dots + restart + dark theme, the delete double-click
  guard, "Leave empty" in the loadout picker. Fixes go through the usual author/review loop. When the owner is
  happy: note "M1 complete" in plan.md.
- The clickable skeleton (`t27-skeleton` branch) was approved by the owner, used as the design source for T27,
  then deleted. The T27 Status in plan.md lists the services API, settings table, session keys and notes.

## Fixes during the M1 hands-on check (all reviewed, approved and pushed; main at `6c582a8`)

- **Pitch-dot PDFs:** Fabrary's "pitch dots" export (vector circles after matchup card names, no pitch text) now
  imports; names with letters outside Windows-1252 are drawn as images and read with **OCR** (tesserocr, core
  dependency, loaded lazily; tessdata_fast model pinned in `data/ocr/`; exact match to exactly one candidate,
  else ask for the text export). Messages always keep pitch words; dots only in card listings. Notes in the T27
  Status, `docs/fabrary.md`, `importers/CLAUDE.md`.
- **Hooks:** decode/encode UTF-8 explicitly (Windows locale is cp1252); the ruff edit hook skips files outside the
  project (`/tmp_hook_*/` gitignored for its tests).
- **Fetch scripts:** `fetch_legality.py` sends a plain client User-Agent, never a browser's (not yet confirmed
  live with a 200 for that exact string; the first real legality fetch will show).
- **Card data:** not updated. "Violent Gusto" (owner's `color_pitch_example.pdf`) is only on an unreleased
  community branch; newest release is still the pinned v8.2.0. Owner: revisit later, together with the wish to
  use the official card vault as the card-data source (plan.md Future).
- Watch the first GitHub CI run on Ubuntu (tesserocr manylinux wheel; the junk-model test must raise, not abort).

## Owner decisions this session (all in spec/plan/Status notes)

- Deck page counts: Decklist (no "of at most"); Main Cards = main deck cards + main equipment incl. weapons and
  slot-overflow spares, caption "60 deck cards + 6 equipment"; Sideboard Cards caption
  "6 deck cards + 7 equipment cards + 1 Demi-Hero" (Demi-Hero part only when > 0; Demi-Heroes always on the
  sideboard side). Same labels on the review count line and split editor totals. Format checks unchanged.
- Deck checks hidden when empty; empty Error/Warning/Info groups hidden.
- Pitch display setting (text or dots), app-wide, stored in the DB (`appsetting` table, migration 0003). Dots
  everywhere a pitch shows: red #d01007, yellow #fff000, blue #1887b9, purple #be95be, thin outline; no emoji;
  table dots half size; radio options fall back to text.
- Loadout: Hands line first, "(2H)"; line-art icons instead of slot labels, also in the decklist; one per
  equipment type and per weapon subtype (placeholder art; "Final icon art" is in plan.md Future).
- Loadout picker: every overflowing group has "Leave empty"; an all-empty choice is refused (library rule), the
  user moves equipment to the sideboard in the split editor instead (owner to confirm at the hands-on check).
- Theme: `[theme.light]`/`[theme.dark]` primaryColor #C4213A (keeps Streamlit's Light/Dark picker).
- `--test-db` flag: fresh empty DB per app start (survives reloads), banner on every page, leftovers of killed
  runs cleaned safely at the next test-mode start. Never put `src` on PYTHONPATH when running the app.
- Demo scaffolding removed from the real app.
- Test strategy (CLAUDE.md step 3): while coding run only the tests for changed code; the full suite and the
  3.14.0 run once before the final commit. Optional later: `pytest-testmon` / `pytest-picked` (not added).

## Open items

- M5: "review pending" needs its own marker (syncs update `Deck.card_db_version`).
- Unconfirmed: whether Fabrary exports accented card names with accents (e.g. "Olé").
- Owner rules: no real Fabrary deck links or ids in the repo (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`); no
  personal data from PDF exports.
