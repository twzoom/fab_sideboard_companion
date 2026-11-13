# Changes: rules and gotchas

Loaded when working in `changes/` (decklist diff, sync service). Also read it before changing `tests/changes/`.

- Diff (`changes/diff.py`): needs no card data, so it imports nothing from `store` (`DeckZone` lives in
  `domain/decklist.py`). Its dataclasses are frozen without `slots` (see `DeckList`) and validate in
  `__post_init__`, so rows rebuilt by M5 fail loudly. `default_loadout` is Fabrary's main-deck equipment, labelled
  "main-deck equipment", never "default loadout" (that wording is for `derive_default` results). `rezoned` and
  cross-pair changes appear only when the old version is rebuilt with its OLD card data: `latest_version` raises
  `DeckListError` once a stored card no longer fits, so don't expect them after a card-DB update.
  `human_summary()` is `()` when nothing changed; the UI shows its own "No changes".
- Sync (`changes/sync.py`): parse → `pick_target` → `stage_sync` (saves nothing) → `confirm_sync(session,
  database, staged, ...)` (one caller-owned transaction, never commits). Keep `SyncTarget`/`DeckChoice`/`StagedSync`
  (deck ids, no ORM rows) across reruns and drop the stage after a confirm (a second confirm is
  stale or a harmless no-op). `confirm_sync` runs every check
  before its first write and raises `StaleSyncError` when the store or card data moved past the stage (the stage
  snapshots the deck's version id, name, format, hero, link, loadout choice and `card_db_version`, the export
  link's holder and the newest deck id). Staging needs a non-empty `CardDatabase.version` (set by `load`;
  fixtures have None: tests wrap the sample DB with `CardDatabase(cards, version=...)`).
- Deck ids can be reused (no AUTOINCREMENT: deleting the highest-id deck frees its id), so revisit the
  new-deck stale check (`newest_deck_id`) if deck deletion is ever added.
- Sync rules: the review drops T18's `NEW_CARD`/`COUNT_CHANGED` split notes (the diff repeats them). A PDF-only
  sync never changes name or format; a hero change clears the stored loadout choice; a final decklist equal to
  the last approved one adds no version. A loadout choice must make `derive_default` equip exactly the chosen
  items (non-empty, nothing dropped or ignored), and a `NeedsChoice` without a choice is refused.
