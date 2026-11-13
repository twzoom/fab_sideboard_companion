# Handover (2026-11-13, second session)

Progress of the session that ran T17. The plan (`plan.md`, "Next up" line and per-task Status notes) is the source
of truth; this file is the short version. The working process is the `pm-task-loop` skill
(`.claude/skills/pm-task-loop/SKILL.md`).

## Where things stand

- **T17 is done** (PDF parser `importers/fabrary/pdf.py`, approved after 3 rounds plus addendum checks). main is
  ahead of origin; the owner pushes. "Next up" in plan.md says T18, but **first** do the docs update below.
- **Paused mid-way:** an agent was updating spec.md, plan.md, docs/fabrary.md and CLAUDE.md with the owner's new
  import decisions and was stopped (usage limit). Its partial spec.md edit is in `git stash` ("partial spec.md
  edit for import decisions"); restart the update from scratch (drop or consult the stash), then review it, then T18.

## Owner decisions (2026-11-13), not yet in spec/plan

1. The deck has its own internal id; the Fabrary link is optional metadata (stored when a text export carries
   it, never asked for; drop `MissingDeckLink`; `Deck.fabrary_link` nullable, unique when set).
2. One import box takes a text export, a PDF, or both (detected by content). PDF-only import: format inferred
   from the hero (no hero is legal in both CC and SAGE), name defaults to the hero, the "white or red" sheet column
   and truncated names (exact name first, then unique prefix) are resolved with card data.
3. Text and PDF given together but their decklists differ (`compare_decklists`): stop and ask for new exports.
4. Syncs: a re-pasted text or re-dropped PDF; target = the open deck, or matched by link. A PDF sync re-infers the
   main/side split and proposes it as staged changes the user confirms. Fork handling: user picks "new deck" or
   "update deck X".
5. Cards missing from the pinned card data (set "Usurp the Shadow Throne", incl. Soul of Existence; upstream
   PR #553): the import fails with a clear message. No vault-provisional fallback for now. T18 tests this with the
   soul_of_existence fixtures.
6. No Fabrary API access request for now (exports only).

## T17 facts later tasks need (details in the T17 Status)

- Fixtures: deck1, sage, cindra_overflow (decklist continues on page 2, empty yellow column), levia (Demi-Hero as
  "Front / Back..." in the equipment table, no matchups), soul_of_existence (purple card listed in the blue
  column; the text export writes "(purple)").
- Notes may start with `+Nx` and then read as a change line; T18/T51 should say an unknown card in a change line
  may be a note.

## Open items for later tasks

- T18 must carry `export.warnings` into `ImportedDeck.warnings`; T19 must call `check_cards`.
- Unconfirmed: whether Fabrary exports accented card names with accents (e.g. "Olé").
- Owner rules: no real Fabrary deck links or ids in the repo (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`); no
  personal data from PDF exports. Owner captures live in the first session's scratchpad `fabrary/` folder.
- T27 (Streamlit shell): agent builds it with AppTest smoke tests, then stop for the owner's hands-on check.
