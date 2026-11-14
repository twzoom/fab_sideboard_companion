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

## Paused mid-work (usage limit): pitch-dot PDF fix (found in the M1 hands-on check)

- Bug: Fabrary PDFs with "pitch dots" (vector circles after matchup card names, no pitch text) failed to import;
  also names with letters outside Windows-1252 are drawn as images. Commits on main, **NOT pushed**:
  `9596db5` (fix), `0e4a575` (review round 1 fixes: dots only in card listings, never in messages; kind filter;
  dot overlap; column in error). Review round 1 was CHANGES NEEDED; M1 (image names) was on hold for OCR research.
- Owner decisions for M1: OCR with **tesserocr as a core dependency** + tessdata_fast `eng.traineddata` pinned
  under `data/ocr/` (sha256 pin, fetch script, Apache-2.0 notice); candidates only names with letters outside
  Windows-1252 (today Riches of Trōpal-Dhani, Twelve Petal Kāṣāya), filtered by column/kind; normalise (strip
  accents, casefold) and accept only an exact match to exactly one candidate, else fail asking for the text
  export; fixture = small synthetic PDF embedding only the real "Riches" name image crop from the owner's
  `color_pitch_example.pdf` plus rendered images (made-up name, Kāṣāya). Research notes and scripts:
  session scratchpad `research/ocr/` (may be gone).
- The OCR author was stopped mid-way; its partial, unchecked work is in **`stash@{0}`** ("ocr-wip: ...":
  `importers/fabrary/name_images.py`, `scripts/fetch_ocr_model.py`, `data/ocr/`, pyproject/uv.lock). Resume
  the author (or a fresh opus author with the decisions above), then review round 2 covering `0e4a575` + the
  OCR commit, then push. Mind `.gitattributes` for the binary model file.
- Queued after that: fix the PostToolUse ruff hook decoding ruff output as cp1252 (owner said fix it; UTF-8 +
  test in `tests/hooks/`); a card-data update task (owner's `color_pitch_example.pdf` has "Violent Gusto",
  missing from pinned v8.2.0). T28 stays paused until the owner says go; then the owner's hands-on check closes M1.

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
