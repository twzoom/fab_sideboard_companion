# Handover (2026-11-13)

Progress of the session that ran T14-T16 and the review of all earlier M1 work. The plan (`plan.md`,
"Next up" line and per-task Status notes) is the source of truth; this file is the short version.
The working process is the `pm-task-loop` skill (`.claude/skills/pm-task-loop/SKILL.md`).

## Where things stand

- **Next up: T17** (Fabrary PDF export parser). An agent was started and stopped at the owner's request
  before it changed anything; restart it from scratch.
- All tests pass on Python 3.14.0 and 3.14.10 (648 incl. slow). main is ahead of origin; the owner pushes.

## Done this session

- **T14 (manual discovery):** Fabrary's API firewalls non-browser clients, so the importer reads Fabrary's
  **exports** instead: the text export (decklist + deck link, main and side merged) and the PDF export
  (matchup changes, turn order, size, notes). Main vs sideboard is inferred from the PDF matchups and
  confirmed by the user. Details: `docs/fabrary.md`. T15-T19 were reworked around this (T20 merged into T19).
- **Review of T1-T13a** (six areas, opus reviewers, fixes on main). Owner decisions from it:
  - Macro, event and placeholder entries and empty type lines are not deck cards (`Card.is_non_deck`).
  - Perched companions (Polly Cranka, Sticky Fingers) are off-hand loadout equipment.
  - A hero name in a type line ("Scurv Companion") restricts the card to that hero.
  - Stale default-loadout choice: nothing left -> ask again; main no longer overflows -> equip all;
    a deliberate non-stale choice is kept even without overflow.
  - Card data and the legality snapshot must have matching versions, or loading fails.
- **Weapon copies (T13 follow-up):** any number of copies of a weapon up to the format limit is normal.
  Identical copies are equipped without asking (bow + duplicate quivers too); unequipped main equipment
  ("spares") counts as sideboard equipment. A hero that can fit none of it is still asked.
- **CI:** downloads the pinned card data (hash-checked) and runs on Python 3.14.0 and the newest uv-managed
  3.14. CPython < 3.14.7 has a frozen+slots dataclass bug (see CLAUDE.md gotcha).
- **T15:** fixtures in `tests/fixtures/fabrary/` (deck1/deck2/sage text exports, redacted deck1 PDF,
  `deck1_split.json` answer key from the API capture).
- **T16:** `importers/fabrary/text.py` (`parse_text_export`, `parse_deck_link`, `check_cards`).

## Open items for later tasks

- T18 must carry `export.warnings` into `ImportedDeck.warnings`; T19 must call `check_cards`.
- Unconfirmed: whether Fabrary exports accented card names with accents (e.g. "Olé").
- Hyper Driver (colorless token + pitched cards) is only checked against the full data, not by a test.
- Before T18: decide how to handle cards missing from the community data (new sets): vault-provisional
  fallback was recommended, never answered.
- Owner rules: no real Fabrary deck links or ids in the repo (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`);
  no personal data from PDF exports. Owner captures live in the session scratchpad only.
- T27 (Streamlit shell): agent builds it with AppTest smoke tests, then stop for the owner's hands-on check.
