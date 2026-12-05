# Changes: rules and gotchas

Loaded when working in `changes/` (decklist diff, sync causes and breaks, sync service, card update). Also read it before changing
`tests/changes/`.

- Diff (`changes/diff.py`): needs no card data, so it imports nothing from `store` (`DeckZone` lives in
  `domain/decklist.py`). Its dataclasses are frozen with `slots` and validate in
  `__post_init__`, so rows rebuilt by M5 fail loudly. `default_loadout` is Fabrary's main-deck equipment, labeled
  "main-deck equipment", never "default loadout" (that wording is for `derive_default` results). `rezoned` and
  cross-pair changes appear only when the old version is rebuilt with its OLD card data: after a card-DB update
  `latest_version` raises on a stored card that no longer fits and `load_latest` leaves it out, so don't expect them.
  `human_summary()` is `()` when nothing changed; the UI shows its own "No changes".
- Causes (`changes/causes.py`, #26): pure, for the M5 review. Every state it resolves (and every #28 target) uses
  the stored tags synced to the OLD decklist: stored rankings may be stale, and syncing them to a new or partial
  decklist sorts joining cards among old ones. `ReviewAnalysis.tags` is what applying a review must save. Partial
  states take the new format. Equipment: all `default_loadout` changes and the choice are one `LOADOUT` cause, so
  no partial state needs a new loadout choice; don't split it. A rule that breaks without changing deck or
  loadout is not in `reviewed`.
- Breaks (`changes/breaks.py`, #27): pure, run on `analyze`'s inputs and result. Listed per (rule, card) only when
  `old` had no problem (owner). Each fix rewrites the original rule for one card: apply one, then rerun `analyze` and
  `find_breaks` with the new rule in both states before another fix of that rule. `follow_only` is per matchup and
  cause (ask `choices_for`, not `Cause.choices`). A format change can leave Preserve offered for a result over a
  restricted limit: the target holds those copies and keeps the restriction Errors (`test_restricted_target_is_reached`).
- Preserve (`changes/preserve.py`, #28): pure; `preserve(PreserveInputs, choices)` returns a `PreserveResult` per
  reviewed matchup with a preserved cause: `disabled` (rule ids newly off; #29 unions them into
  `Matchup.disabled_rule_ids`), `rules` (new hero rules to save, ids from `new_id`), `error`
  (`preserve.no_progress`, the matchup stays in the review). Every resolution uses the tags synced to the OLD decklist.
  Pass 1 freezes any residual (none: `rules` is empty); the error needs a later pass that switches off nothing new.
  Rules are compared by the deck/loadout change they made (`AppliedRule.before/after`, `ResolvedMatchup.applied`).
  Loadout differences freeze as zone/hands/modular actions (not add/cut). A frozen rule can raise stacking Warnings
  (the matchup needs attention until acknowledged); #29/#30 should show them. Choosing Preserve where `choices_for`
  doesn't offer it, or for a cause that doesn't list the matchup, raises `ValueError`.
- Review (`changes/review.py`, `review_apply.py`, #29; imports run sync_confirm -> review ->
  review_apply): `submit_sync` applies a new deck and a sync whose `analyze` reviews no matchup at once
  (`apply_now`: all Follow, saves `analysis.tags`, a stored deck that needs a loadout
  choice skips the analysis), else stores a `PendingStage` (final decklist and explicit loadout choice; the rest is
  rebuilt by `open_review`). Choices and fixes are opaque to `store`. `open_review` recomputes everything: stored
  fixes run through `with_fixes` (fix, rerun `analyze` + `find_breaks` on both states, next; a fix with no matching break
  is ignored), then stored choices that no longer match (cause gone, Preserve not offered) are ignored, then `preserve`.
  Open loadout picks (#127): a sync or edit whose new state needs a loadout choice (the old one doesn't) is stored
  pending unanalyzed; `open_review` raises `LoadoutPickNeededError` (`LoadoutChoiceNeededError` stays the stored deck's),
  `pending_pick` / `answer_pick` handle it. `changes/deck_edit.py`: `stage_edit` + `edited` (a moved card sets KEEP)
  feed `submit_sync`; `answer_pick` takes the editor's decklist, choice and modular slots (`Answers`).
  Staged types (#151, `sync_stage`): `StagedChange` is every case (edit, reloaded pending stage, sync) and what
  `submit_sync`/`confirm_sync` take; `StagedSync` (only `stage_sync` builds it; only it creates a deck) adds the
  review's `diff`, `other_split`, `newest_deck_id`, `copy_*`. `export` (`ExportFacts`: link, warnings, split
  notes, `pdf_has_matchups`) is `None` when no export brought anything (an edit, also reloaded). Don't give an
  edit placeholder values. `PendingStage` is stored: `tests/changes/test_stored_reviews.py` pins it.
  Modular slots (#128) are intent beside the choice: `StagedChange.kept_zones` carries them,
  `Answers.modular_zones=None` keeps the stored ones, and a slot-only change needs no review.
  `Review.preserved` errors block `apply_review` (`ReviewIncompleteError`). A card-data update leaves the row; the next
  open re-stages it (`PendingUnreadableError` when cards no longer fit: `discard_pending`); any other deck change is
  `StaleSyncError`. `cause_ref` is a stored choice's key: changing its text orphans stored choices. `ui` calls `submit_sync` (#30).
  `confirm_sync` stays the write step (`validate_sync` runs its checks).
- Sync (`changes/sync_target.py`, `sync_stage.py`, `sync_confirm.py`; imports run only confirm → stage → target):
  parse → `pick_target` → `stage_sync` (saves nothing) → `confirm_sync(session,
  database, staged, ...)` (one caller-owned transaction, never commits). Keep `SyncTarget`/`DeckChoice`/`StagedSync`
  (deck ids, no ORM rows) across reruns and drop the stage after a confirm (a second confirm is
  stale or a harmless no-op). `confirm_sync` runs every check
  before its first write and raises `StaleSyncError` when the store or card data moved past the stage (the stage
  snapshots the deck's version id, Fabrary name (not the own name: a rename is not stale), format, link,
  loadout choice, `pdf_split_mode` and `card_db_version`, and a new deck's stage the newest deck id). Staging needs a non-empty
  `CardDatabase.version` (set by `load`; fixtures have None: tests wrap the sample DB with
  `CardDatabase(cards, version=...)`).
- Left-out cards: sync and matchup import load the deck with `repo.load_latest`. `StagedChange.left_out` are the cards
  `previous` lacks; `deck_changes()` lists each as dropped (never "No changes") and `confirm_sync` adds a version even
  when the final list equals `previous` (the stored rows differ), which clears their Errors. `stage_sync` refuses only
  an unreadable hero.
- Fork (#35): `stage_sync(copy_from=)` (new deck, same hero) sets `StagedSync.copy_*`; `_check_current` checks the source
  before the first write, `confirm_sync` runs `copy_plan` after `create_deck`; `sync_target.copy_sources` lists sources.
- Deck ids are AUTOINCREMENT (never reused while migrations keep the sequence, store/CLAUDE.md;
  `delete_deck` exists): `newest_deck_id` reads `sqlite_sequence`, the
  highest id ever given, so a deck created and deleted between a new-deck stage and its confirm still makes the
  stage stale. Don't switch it back to `max(Deck.id)`.
- Target (owner 2026-11-13, 2026-11-21): `pick_target(session, parsed, open_deck_id=None)` never raises: exactly one
  saved deck with `parsed.hero_key` holding the link: that `SyncTarget`, no question; two or more:
  `DeckChoice(LINK_MATCH, ...)` with those decks first (`TargetOption.link_match`, newest `modified_at` first, they
  bypass the stated-format filter) and the newest preselected (`DeckChoice` validates this); the link held only by
  other-hero decks: `DeckChoice(LINK_OTHER_HERO, (new deck,), hero_mismatch=HeroMismatch(...))` naming the newest of
  them (the new deck takes the link, those decks stay as they are); nothing saved: `NEW_DECK`; else
  `DeckChoice(reason, options, preselected)`: "new deck" first, then decks with `parsed.hero_key` and, when
  `parsed.stated_format` is set (card list txt), that format. `TargetOption.modified_at` is the deck's aware UTC
  time. `open_deck_id` only sets `preselected` when it is an option and there is no link match (unknown ids ignored).
  A deck's hero never changes: `stage_sync` refuses another hero's target and `diff` two heroes; don't add
  other-hero decks to the choice.
- Split mode: a decklist registration pdf sync of an existing deck passes
  `keep_split=KEEP or (INFER and the decklist registration pdf has no matchups)` to `build_deck` (owner 2026-11-17;
  `split_mode` stays INFER, `split_label` says "kept from your saved split (the decklist registration pdf has no
  matchups)"). `StagedSync.other_split` (`SplitOption`) is the other mode's decklist, set only when it differs: the
  review asks only then (#127). A new deck always infers (`split_mode=` ignored) and `confirm_sync` saves KEEP, with or
  without a PDF. For an existing deck `stage_sync(..., split_mode=)` is the review's choice (ignored without a PDF),
  `before.pdf_split_mode` stays the stored one for the stale check, `confirm_sync` saves it, and `split_mode_change` /
  `deck_changes()` list the change. KEEP gives only carry-over notes (no `UNUSED_SIDEBOARD`/`SIZE_MISMATCH`, owner
  decision 2026-11-13). The stale check compares `pdf_split_mode` only for a stage with a PDF (`split_mode` set).
- `StagedChange.link_warning`: the review's WARNING when an existing deck's own link is replaced (owner
  2026-11-13); `deck_changes()` still lists the plain change line. The link rule moves nothing off other decks:
  `LinkChange` has no `taken_from` and no note.
  The own name never changes on a sync (`name` stays `before.name`); a card list txt sets `fabrary_name`
  (`fabrary_name_change`, "Fabrary name set to/changed from"), a new deck's own name starts as the import's name.
- Format: `stage_sync(..., fmt=)` matters only for a new deck from a PDF alone with `parsed.format` None: missing
  raises `FormatNeededError` (a `SyncError`, `.options`), another value than `parsed.format_options` a `SyncError`.
  An existing deck builds with its own format (also
  when its hero is no longer legal in it), a card list txt states it. Matchup import builds with the deck's format.
- Sync rules: the review drops the importer's `NEW_CARD`/`COUNT_CHANGED` split notes (the diff repeats them).
  A registration-pdf-only sync never changes the Fabrary name or format; a final decklist equal to
  the last approved one adds no version. A loadout choice must make `derive_default` equip exactly the chosen
  items (non-empty, nothing dropped or ignored); a `NeedsChoice` without a choice is saved as open (#127).
- Matchup import (`changes/matchup_import.py`): `stage_matchup_import` (saves nothing; plain data with the deck id)
  -> answers keyed by PDF index -> `confirm_matchup_import` (every check before the first write, never commits).
  Re-running never overwrites a matchup: a PDF matchup whose stripped name equals a stored
  `Matchup.fabrary_name` is `skipped` naming those heroes (every PDF matchup with that name, two same-named ones
  both; owner decision 8; `NAME_IMPORTED`), then mapped names whose hero has a plain matchup (`ALREADY_THERE`);
  questions offer every legal hero (`offered`; `taken` lists the stored plans) and are answered with a `HeroAnswer`;
  `HeroQuestion.draft` carries the draft and its warnings; a mapped hero that got a plain matchup since the stage is
  skipped, a picked plan taken since is refused, never a `DuplicateMatchupError`. Stale check:
  newest version id, loadout choice, format and card data version, compared before the default loadout is derived.
  A matchup that no longer fits the deck imports as far as possible (owner decision 7: `draft_matchup` warnings,
  stored as `Matchup.import_warnings`); only a hero mismatch, unknown cards or a non-deck, non-equipment line stop the
  stage. The default loadout must not need a choice (`LoadoutChoiceNeededError`). Several heroes for one matchup get
  rule copies with new ids; `SkippedMatchup.heroes` is a tuple.
- Legality overrides apply to old card data too: an entry an old version doesn't fit makes it unloadable (no card
  changes listed, every current flag of those decks counts as new; accepted, `docs/card_data.md`).
- Card update (`changes/card_update.py`, #80): no review. `apply_card_data` moves every deck whose
  `card_db_version` differs (via `repo.set_card_db_version`, `modified_at` unchanged), flushes, never commits, and
  returns `None` when there is nothing to do or no earlier version is known. Each deck's old and new states are
  resolved from loaded inputs (`load_inputs` + `deck_resolution.resolve_deck`) before its move. Newly flagged = a
  new deck-check Error/Warning fingerprint, a matchup that left Ready, or newly unreadable or needing a loadout choice. A second update merges
  into the pending summary (oldest `from_version`, union of decks; a deck flagged by both gets all new flags,
  errors first, without duplicates, all "no longer Ready" heroes and the newer reason, else the earlier one); `pending_summary` drops deleted decks from its
  lists, not from `deck_count`. The summary is stored JSON: a changed model reads old values as none.
- Lifecycle (`changes/matchup_lifecycle.py`, #33): `apply_card_data` runs per deck, after its `before` state and
  before `set_card_db_version`: `sync_archive` (archive/restore + `matchupnoticerow` notices; needs only card data), then
  `suggest_new_heroes` (released new heroes from the comparison; none when the old data won't load), then `after`.
  `not_ready` ignores heroes archived by this update. `MovedDeck`/`FlaggedDeck` carry `archived`/`restored`; a deck
  with either keeps the summary (`has_lifecycle`; never quiet), and an archive then restore cancels in a merge.
  The sync review drops archived matchups from the old inputs (`review._inputs`).
- New sideboard cards (`changes/new_cards.py`, #130): `record` runs after every write of `apply_now` and `apply_review`
  and judges the SAVED result by resolving it (owner: a Preserved-away card counts); never read it off
  `analysis.causes`, whose attribution is not "did this card change a matchup". Left-out cards are not new.
  The sideboard is `engine.new_cards.sideboard`: an export without a split stores every arena card as `default_loadout`,
  and what the saved choice leaves unworn (spares) is sideboard equipment.
- Plans (#41): what is per matchup is keyed by `PlanKey` (`Matchup.key`): review choices `(Cause, PlanKey)`,
  breaks' `plans`, Preserve results, new-card dismissals, suggestion `Decision.keep`. Hero tags, legality, archiving
  and notices stay per hero.
