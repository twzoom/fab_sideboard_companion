# Handover (2026-11-13, fourth session)

The plan (`plan.md`, "Next up" line and per-task Status notes) is the source of truth; this file is the short
version. The working process is the `pm-task-loop` skill (`.claude/skills/pm-task-loop/SKILL.md`).

## Where things stand

- Done, reviewed, approved and pushed this session: T23 (migration 0001 + review fixes), T24 (deck repository),
  T25 (decklist diff), T26 (sync service), and a new task **T26b** (import target rules, per-deck PDF split
  mode, deck deletion, migration 0002). main is fully pushed at `78361c3`. "Next up" is **T27** (last task of M1).
- **T27 mockups are approved by the owner.** Design canvas: https://claude.ai/artifact/2zRh7raR1d79ST4kSD9atq
  (8 boards with widget maps; read it with the Artifact tool, `path` "project/canvas.json" then each
  `project/*.dc.html`). The T27 task text in plan.md was rewritten by T26b to match all owner answers.
- **T27 skeleton in progress (interrupted by the usage limit).** The owner asked for a clickable skeleton first:
  - On local branch **`t27-skeleton`** (from main `78361c3`, nothing committed yet, never push it).
  - No tests, no review round; owner clicks around and asks for changes; then the real T27 build continues
    from it with tests + review and lands on main.
  - The interrupted author's partial files (`src/fab_sideboard_companion/ui/demo.py`, `ui/fake_engine.py`,
    `ui/models.py`) are in **`stash@{0}`** ("t27-skeleton: partial ui files ..."), so the tree passes pyrefly.
    They had 10 pyrefly errors (`fake_engine.py:221`, `replace(..., **_pdf_extras(pdf))` typed as `object`).
    A fresh author may `git stash pop` on `t27-skeleton` and reuse them, or drop the stash and start over.
  - Requirements given to the skeleton author (restart with a fresh `opus` author):
    - Screens talk only to `ui/services.py` (shaped like the real T27 calls); the skeleton's implementation returns
      canned data from `ui/demo.py` and keeps state in `st.session_state`. Never touch a DB or FAB_SIDEBOARD_DB.
    - Demo data from the owner's fixtures (`tests/fixtures/fabrary/` deck1, deck2, cindra_overflow, levia);
      placeholder link only.
    - A "Demo scenarios (skeleton only)" expander at the bottom of the sidebar jumps to every board state (no
      decks, deck view flags/loadout warning/SAGE/delete dialog, import errors incl. 2 MB, each target-choice
      variant incl. different hero, review normal/link warning/No changes/stale/KEEP vs INFER/no-matchups
      label, new-deck review with loadout picker, each DB startup error). The normal path also works end to
      end with demo data.
    - Show cheaply: 2 MB check, .pdf and .txt accepted, scrollable sidebar list, delete dialog confirm apart from
      "Delete deck" and ignoring clicks ~1 s, live "your edit" tag, Confirm disabled until loadout answered.
    - Banner "Skeleton: demo data, nothing is saved"; `primaryColor` #C4213A in `.streamlit/config.toml`.
    - ruff, ruff format, pyrefly clean; fast tests pass; ui/ is omitted from coverage. Check it starts headless
      (`uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py --server.headless true`);
      optional AppTest smoke in scratch only. Commit on the branch only; don't update plan.md Status.
  - Then give the owner the run command: `uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py`.

## Owner decisions this session (all in spec/plan/Status notes)

- Import flow (T26b): one sidebar entry point "Import or sync a deck"; a Fabrary-link match syncs that deck
  with no question; otherwise "new deck" or a dropdown of same-hero decks (also same format when a text export
  states one; a PDF alone lists any format). The open deck only preselects. No Sync button on the deck page.
- No hero swaps: a link match with another hero offers only "Import as a new deck" (new deck takes the link).
  Engine hero-change code kept but hidden (`stage_sync(..., allow_hero_change=False)`); "Hero change on sync"
  is in plan.md Future.
- Per-deck PDF split mode: INFER (default) or KEEP (like a text sync); KEEP gives no size notes. New decks infer.
- Delete deck: permanent, one confirm click guarded against double-click; deck ids never reused
  (AUTOINCREMENT; a `deck` table rebuild must save/restore `sqlite_sequence`, see store/CLAUDE.md).
- Syncing into a deck with a different link: a warning box; confirm replaces the link.
- PDF-only sync never changes name or format. Unchanged sync adds no version. Hero change clears the loadout
  choice. A different deck name from a text export is shown in the review and applied on confirm.
- T27 UI: PDF cap 2 MB; uploader also takes .txt; simple split editor in the review; deck flags info-only in
  T27 (acknowledging is T44); scrollable deck list; deck list sorts ignoring accents and case.
- Process: the PM pushes main once a task is approved (skill updated); UI tasks get mockups approved before
  code (saved in memory).

## Open items

- T27 real build after the skeleton: `upgrade_database()` once at start (`st.cache_resource`), block on
  `DatabaseUpgradeError` (incl. `UnversionedDatabaseError`) / `DatabaseTooNewError`; engine via
  `st.cache_resource`; keep deck ids and `StagedSync` across reruns, drop the stage after confirm; AppTest smoke
  tests; then stop for the owner's hands-on check (M1 complete).
- M5: "review pending" needs its own marker (syncs update `Deck.card_db_version`).
- Unconfirmed: whether Fabrary exports accented card names with accents (e.g. "Olé").
- Owner rules: no real Fabrary deck links or ids in the repo (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`); no
  personal data from PDF exports.
