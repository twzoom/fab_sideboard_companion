# Handover (2026-11-13, third session)

The plan (`plan.md`, "Next up" line and per-task Status notes) is the source of truth; this file is the short
version. The working process is the `pm-task-loop` skill (`.claude/skills/pm-task-loop/SKILL.md`).

## Where things stand

- Done and approved this session: the docs update for the 2026-11-13 import decisions, T18 (split inference),
  T19 (import facade), T21 (store tables), T22 (DB engine + Alembic wiring). Each Status note in plan.md has the
  details later tasks need.
- **T23 is committed (2d292dc) but not yet reviewed.** The round-1 reviewer was stopped for the session pause.
  Start a fresh `opus` reviewer on 2d292dc (round 1 of max 3). Probe in particular:
  - hand-check `0001_initial.py` against `store/models.py`;
  - that `test_no_pending_autogen_diff` and the check-constraint test fail on an unmigrated model change
    (prove it in scratch);
  - backup retention (`_prune_backups`, `KEEP_BACKUPS=5`): similar DB names (`library.db` vs `library.db2`),
    `-N` suffix order, unparsable names, and that it never deletes the backup just made;
  - a DB that has the tables (from `create_all`) but no `alembic_version`: what does `upgrade_database` do?
- "Next up" in plan.md already says T24; review T23 first. T23 is already pushed, so review fixes land as new
  commits on top.
- **CLAUDE.md restructure (committed in 2cec9d8):**
  - The store and importer gotchas now live in `src/fab_sideboard_companion/store/CLAUDE.md` and
    `src/fab_sideboard_companion/importers/CLAUDE.md`.
  - Tell every author/reviewer working on store or importers (including the T23 reviewer) to read the
    folder's `CLAUDE.md`. A nested `CLAUDE.md` does not load for `tests/` edits on its own.
  - New subsystem gotchas go there, not in the root `CLAUDE.md`.
- main is fully pushed; the stash is empty.

## Owner decisions this session (all written into spec/plan/Status notes)

- Sync target and link rule: no question when unambiguous; otherwise the user picks the deck or "new deck".
  The deck updated or created takes the export's link, and any other holder's link is cleared with a note.
- A PDF-only import whose hero is legal in neither CC nor SAGE fails, naming the hero. A re-dropped PDF's
  matchups are ignored except for split inference.
- Text-only sync: removed copies come out of the sideboard first. Size mismatches are a note. A token-only
  name in the PDF white-or-red column is dropped with a warning.
- New decks default to turn order SECOND. Deck versions store cards only (not hero, name or format).
- The DB lives in the OS user data folder (`FAB_SIDEBOARD_DB` overrides). It auto-upgrades at start after a
  timestamped backup; a failed upgrade restores the backup and raises an error naming it; keep the 5 newest
  backups.

## Open items for later tasks

- T26: link move order (clear the other holder, flush, set); `derive_default` with the deck's stored choice.
- T27: call `upgrade_database()` once at start (`st.cache_resource`) and block on `DatabaseUpgradeError` /
  `DatabaseTooNewError`; hold the engine via `st.cache_resource`; cap the PDF upload size. The agent builds it
  with AppTest smoke tests, then stop for the owner's hands-on check.
- M5: a persisted "review pending" state needs a status column or staging storage.
- Unconfirmed: whether Fabrary exports accented card names with accents (e.g. "Olé").
- Owner rules: no real Fabrary deck links or ids in the repo (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`); no
  personal data from PDF exports. Owner captures live in the first session's scratchpad `fabrary/` folder.
