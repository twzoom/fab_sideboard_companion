# Store: rules and gotchas

Loaded when working in `store/`. Also read it before changing `tests/store/` or writing a migration.

- Store tables (`store/models.py`) use default table names (`deck`, `deckversion`, `deckversioncard`; an explicit
  `__tablename__` fails pyrefly). Pitch is an int 0-4 NOT NULL with a CHECK, enums are VARCHAR + CHECK of the
  values, timestamps use `UtcDateTime` (naive datetimes rejected). `metadata.naming_convention` names every
  constraint (give uq/ck a short name, the table is prefixed); batch migrations need names. Autogenerate emits check
  constraints inside a new `create_table` but does not detect added or changed ones on existing tables: an enum
  value change needs a hand-written batch migration recreating the named check.
  `deck` is `sqlite_autoincrement` (ids never reused): its PK is inline and unnamed (no `pk_deck`). Every batch
  recreate of `deck` must (1) pass `table_kwargs={"sqlite_autoincrement": True}` (reflection drops AUTOINCREMENT;
  the head-vs-`create_all` test checks it) and (2) keep the sequence: the drop deletes its `sqlite_sequence` row
  and the copy reseeds it from max(id), so a deleted deck's id would come back. Save `SELECT seq FROM
  sqlite_sequence WHERE name = 'deck'` before the batch; after it, if saved, `DELETE FROM sqlite_sequence WHERE
  name = 'deck'` then `INSERT INTO sqlite_sequence (name, seq) SELECT 'deck', max(:saved, coalesce(max(id), 0))
  FROM deck` (copy `_saved_deck_seq`/`_restore_deck_seq` from `0002`: revisions don't import the app).
  `test_deleted_deck_ids_stay_used_through_later_migrations` fails when a revision forgets it.
  Migration `0008` adds `LL` to `ck_deck_format`; its downgrade refuses while a Living Legend deck exists.
  Migration `0015` adds `no_preference` to both turn-order checks; its downgrade refuses while it is stored.
  Migration `0016` adds `Deck.default_modular_zones` (`[[zone, name, pitch]]`, NULL: automatic), written only by
  `repo.set_modular_zones` (touches the deck) and read as `StoredDeckList.modular_zones`.
  SQLite enforces foreign keys only with `PRAGMA foreign_keys=ON`. JSON columns (`default_loadout_choice`) are not
  change-tracked: assign a fresh `encode_choice(...)`, never edit in place.
  `Deck.fabrary_link` is not unique (migration `0005`: plain index `ix_deck_fabrary_link`; several decks may share a
  link; the `0005` downgrade refuses while two do). `Deck.fabrary_name` is the Fabrary name (nullable, separate from
  `name`); `Deck.modified_at` is the last saved change to the deck: every repo deck writer (`create_deck`,
  `update_deck`, `set_fabrary_name`, `set_hero`, `set_link`, `add_version`, `set_loadout_choice`, `set_pdf_split_mode`, `set_turn_order_default`) stamps it via
  `repo.touch_deck` and the one clock `repo._now` (tests patch it); the `plans.py` writers (tags, rules, matchups, acks) stamp it too.
  The one exception: `set_card_db_version` (applying new card data) does not; syncs use `update_deck`.
  Raw SQL inserts into `deck` need `modified_at`.
- DB access (`store/db.py`): path = argument > `FAB_SIDEBOARD_DB` > `platformdirs` user data dir `library.db`. An
  autouse fixture in `tests/conftest.py` points the env var at a tmp file: never touch the user folder, and never
  `delenv` it in a fixture (a test that must show the argument wins sets it to a sentinel and asserts it is not
  created). `get_engine` caches one engine per path (`dispose_engines()` before deleting/replacing a file on Windows),
  `foreign_keys=ON`. Migrations use `get_migration_engine`: driver autocommit + explicit `BEGIN` (pysqlite commits
  each DDL otherwise), `transactional_ddl=True` (no `begin_transaction()`: all pending migrations are one
  transaction), FKs OFF, `foreign_key_check` before commit. `upgrade_database(path)` backs up (`<db>.<UTC>.bak`) only
  when a file exists and is not at head; a failure restores the backup and raises `DatabaseUpgradeError` (`.backup`;
  the message has only the error type + first line, `error.orig` for a `DBAPIError`, the full error is `__cause__`);
  an unknown revision raises `DatabaseTooNewError`. A file with no version but any of the app's tables, as a table or
  view in any case (`SQLModel.metadata`, which `db.py` fills by importing `store.models`; unrelated tables don't
  count) raises `UnversionedDatabaseError` (a `DatabaseUpgradeError`, `.backup` None; the message names at most 3
  tables): no backup, nothing changed, never auto-stamped. `env.py` rejects `-x`/`sqlalchemy.url`, renders app types
  as `sa.String(n)`/`sa.DateTime()` (`render_item`); run ruff on a new revision (import order). After a successful
  upgrade `_prune_backups(db, new_backup)` keeps the new backup plus the 4 newest other `<db>.<stamp>[-N].bak`
  (`KEEP_BACKUPS` = 5, `-N` numeric); best effort: an undeletable file is logged (`logging`) and skipped, it never
  raises. Never after a failure.
- Repository (`store/repo.py`): functions take the `Session` first, flush but never commit (the caller owns the
  transaction). A `deck` argument must be loaded in that same session (else `ValueError`): keep deck ids across
  sessions and UI reruns, not `Deck` rows, and reload with `get_deck`. Set a link via `set_link` (it
  clears no other deck; links are canonical deck ids, `domain.deck_id.is_deck_id`); `find_decks_by_link` lists every
  holder, newest `modified_at` first. `create_deck` takes no link or Fabrary name: `set_link` and `set_fabrary_name`
  set them, in the caller's transaction. The newest version is the highest `DeckVersion.id`, never
  `imported_at`. Change the hero with `set_hero`, always followed by `add_version` in the same transaction (it
  requires the decklist's hero). Name/format/`card_db_version` change via `update_deck` (None = unchanged), the
  loadout choice via `set_loadout_choice`, the PDF split mode via `set_pdf_split_mode`; `latest_version_id` and
  `newest_deck_id` (from `sqlite_sequence`: counts deleted decks) feed the sync's stale-stage check. `delete_deck`
  relies on the DB's `ON DELETE CASCADE` (every per-deck table needs it) and refuses a connection with foreign keys
  off. The in-memory `engine`/`session` test fixtures live in `tests/conftest.py` (the sync tests use them too).
  App settings (migration `0003`): table `appsetting` (`name` PK, `value` string), app-wide, no deck id.
  Read/write only through typed repo pairs (`get_pitch_display`/`set_pitch_display`, name constant
  `PITCH_DISPLAY_SETTING`; `get_print_needs_attention`/`set_print_needs_attention`, name `pdf_needs_attention`,
  `true`/`false`, default on; `get_show_unreleased`/`set_show_unreleased`, name `show_unreleased_heroes`,
  `true`/`false`, default on); an unknown stored value is logged and read as the default (display-only settings).
  `get_pitch_warning`/`set_pitch_warning` (name `pitch_warning`; JSON owned by `domain/pitch_warning.py`): an
  unreadable value is logged and read as the default although it affects matchup statuses, because the defaults are the
  safe, documented behavior and the app must keep working.
  `get_hero_nicknames`/`set_hero_nicknames` (name `hero_nicknames`; JSON owned by `domain/hero_names.py`): absent or
  unreadable reads as the prefilled nicknames; a saved map is the whole list.
  `get_pdf_layout`/`set_pdf_layout`/`delete_pdf_layout` (name `pdf_layout`; migration `0010` deleted the older
  per-version layouts): the JSON is opaque text here, owned and validated by `pdf/settings.py` (`store` never imports
  `pdf`). `get_`/`set_card_data_applied` (name `card_data_applied`) and
  `get_`/`set_`/`delete_card_update_summary` (name `card_update_summary`): opaque JSON here, owned and validated by
  `changes/card_update.py`.
- Sideboard plans (migration `0004`, repo `store/plans.py`, same session/flush rules as `repo.py`, shared checks in
  `store/_session.py`): tables `roletagrow`, `corecardrow`, `rankingrow` (one row per ranked card, `position` from 0),
  `opponenttagrow` (hero name only: heroes are pitchless), `rulerow`, `matchuprow` (unique per plan, see Plans below; nullable
  `turn_order`, one `note` as typed: migration `0009` combines the former short and full note, and its downgrade
  copies it into both), `disabledrulerow` and `ackfingerprintrow` (per matchup), `pairackrow` (per deck,
  CHECK `first_rule_id < second_rule_id`). Every one cascades from `deck` (directly or via `matchuprow`);
  disabled-rule and pair rows also cascade from `rulerow`, so `delete_rule` needs foreign keys on. `rulerow.rule_json`
  is TEXT holding `Rule.to_json()` (not `sa.JSON`, so it stays the stable form); `rulerow.id` is derived from it
  (checked on load); no scope/priority columns. Edit a rule by updating its JSON in place: delete + re-insert (or
  `INSERT OR REPLACE`) would cascade away its disabled-set and pair rows. Replace a set of rows with a bulk
  `session.exec(delete(...))` first (the unit of work inserts before it deletes). Rule ids are global (the PK): a rule
  id of another deck is refused. Stored values are re-validated on load (domain errors). Migration `0006`: nullable
  `matchuprow.fabrary_name` (plain `add_column`) and child table `importwarningrow` (`position` from 0, cascades
  from `matchuprow`, replaced with the matchup's sets). `plans.reorder_rules` needs every rule of one scope (priorities
  `0..n-1`); `add_rule_last` ignores the rule's own priority; `rename_*_tag` write nothing when refused. Migration
  `0007`: `stattagrow` (a deck's statistic tags, `position` from 0, `load_stat_tags`/`save_stat_tags`); `save_tags`
  prunes role entries no longer in use (inferred and `core` stay), so `rename_role_tag` loads the list before it and
  saves the renamed one after.
- Plan copy (`store/plan_copy.py`, #35): `copy_plan` into an empty same-hero deck gives every rule a new id (disabled rules and
  pair acks follow); no fingerprint acks (they can hold rule ids), import warnings or matchup `fabrary_name`; `archived` only
  between equal formats.
- Pending review and change log (migration `0011`, `store/pending.py`): `pendingreviewrow` (one per deck, `stage_json`
  owned by `changes/review.py`), `pendingchoicerow` (hero + `cause_ref`), `pendingfixrow` (`rule_id` is plain text, no
  FK: a rule gone since the stage leaves the row unmatched), `changelogrow` (`summary_json` owned by
  `changes/change_log.py`), `matchuprow.archived` (#33). `Choice`/`FixKind`/`LogKind` live in
  `domain/enums.py`. None of these writers stamps `Deck.modified_at` (an exception like `set_card_db_version`); the
  clock is `repo.now()` (tests patch `repo._now`).
- Matchup notices (migration `0012`, #33): `matchupnoticerow` (deck + `NoticeKind` suggested|archived|restored + hero
  name, unique). `plans.add_notices/list_notices/delete_notices` and `plans.set_archived` do not stamp `modified_at`;
  `create_matchup` drops the hero's suggestion, `delete_matchup` all its notices with the hero's last plan.
- Cards the card data can't read: `repo.load_latest` leaves a stored card that is missing or no longer fits its zone
  out of the in-memory `DeckList` (`left_out`; an Error each, `left_out_flags`) and never changes the rows, so it
  returns with card data that has it. Use it (and `StoredDeckList.loadout_choice` for the saved choice) wherever a
  deck must stay usable; the strict `latest_version` is for callers that must refuse. An unreadable hero still raises.
  Known limit: a tag edit while a card is gone saves rankings synced to the lenient list, so the card rejoins at the
  bottom when it returns (role tags and `core` stay).
- Resolve service (`store/resolution.py`): read only, never writes; it only loads (`load_inputs` ->
  `DeckInputs`; `resolve_matchup`/`resolve_all` wrap load + resolve). Resolution is `engine/deck_resolution.py`
  (`resolve_deck`, `resolve_deck_matchup`, no session); store may import engine, never the reverse
  (`tests/test_layering.py`).
  `load_inputs` skips the version check: inputs belong to the card data they were loaded with (`decklist`, `left_out`),
  so load once per version to compare card data (other `cards` only when they read every decklist card).
  `MatchupResult.start` is the default configuration (for Out/In), `MatchupResult.tags` the synced deck tags (PDF
  statistics). Stored rankings can be stale against the newest version: resolution syncs them in memory (`sync_tags`),
  not written back. Known limit: a card that leaves and returns with no tag save in between keeps its stored
  ranking slot instead of joining at the bottom (writing synced rankings back at sync approval is M5). Tag edits
  (UI) should start from and save `current_tags`, so the synced rankings are kept. Every result carries the left-out
  Errors; a gone opponent hero gives the start configuration plus `HERO_NOT_IN_DATA`. `deck_checks` is the deck's own
  flags.
- Throwaway DB (`store/throwaway_db.py`, the app's `--test-db`): one `fab-sideboard-test-db-*` temp folder per
  process. Its state is a `SimpleNamespace` on `sys` (`STATE_NAME`), so re-imports of app modules (Streamlit's
  source watcher) and "Clear cache" can't reset it. The running process holds an OS lock on `in-use.lock`
  (`msvcrt`/`fcntl`). At start, leftover folders are removed only if they are direct children of the temp folder,
  real directories (no symlink/junction), at least `GRACE_SECONDS` (60) old (a starting run's folder isn't
  locked yet; `database_file` also retries `ATTEMPTS` times if its new folder vanishes), hold only
  `library.db[-journal|-wal|-shm]`, `library.db` + `db.BACKUP_SUFFIX` backups and the lock file (checked again
  once locked), and their lock can be taken; the DB file is deleted first, so a failure leaves the folder whole.
  Tests use the root `throwaway_state` fixture (fresh state in tmp, no real `atexit`).
- Migrations: new one = change models, then with `FAB_SIDEBOARD_DB` at a scratch file run
  `uv run alembic revision --autogenerate -m "<msg>" --rev-id 000N`, rename the file to `000N_<slug>.py` (the ini
  template adds a date), hand-check it (CHECK changes on existing tables are not detected), ruff it. Freeze
  constraint names: every name, including `sa.Enum(..., name=...)` (it names the enum's CHECK), goes through
  `op.f("<full name>")`, e.g. `op.f("ck_deck_format")`; a plain name would pick up the live naming convention.
  `tests/store/test_migrations.py` guards upgrade/downgrade, empty `compare_metadata`, check constraints, frozen
  names and `create_all` equal to head (columns compared by name, not order: batch `add_column` appends). It is not
  pinned to revision ids: compare with `db.head_revision()`; its throwaway revision `zz_test` is written on top of
  the real head in a copied folder, and test data is inserted at `0001` (0001-shaped SQL) and then upgraded through
  every real revision, so a new real migration must carry such rows. A new NOT NULL column on an existing table:
  `server_default` in one batch recreate, dropped (`alter_column(..., server_default=None)`) in a second (see
  `0002`); model defaults stay Python-side.
- New sideboard cards (migration `0013`, `store/new_cards.py`, #130): `newcardrow` (deck + card) and
  `newcarddismissalrow` (card + hero name, cascades from the card row). Hints like notices: no `modified_at` stamp,
  not copied by a fork; `plans.delete_matchup` drops the plan's dismissals.
- Plans (#41, migration `0014`): `matchuprow`, `pendingchoicerow` and `newcarddismissalrow` are unique per deck + hero +
  `kind` + `variant_name` (custom names compare ignoring case: `PlanKey.slot`, checked in `plans`, not by the DB);
  the downgrade refuses while variants exist. Rules stay hero-scoped: `add_hero_rule` switches a new one off in the
  other plans, and `delete_matchup(key)` also deletes the hero rules on in no remaining plan (`rules_deleted_with`);
  `set_archived` and notices stay per hero.
- Targets (#134): `MatchupRow.hero_name` may be a target key name (`domain/targets`), no migration. Anything that
  renames an opponent tag must move the matchups, rules, pending choices and dismissals keyed by it.
