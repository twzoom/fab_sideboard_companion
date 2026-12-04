# UI: rules and gotchas

Loaded when working in `ui/`. Also read it before changing `tests/ui/`. Run the app with
`uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py`.

- Layout: `app.py` (entry: upgrade DB, load and apply card data, read the pitch setting, sidebar, current screen),
  `services/` (package: `core` startup, card data, settings, session helpers; `decks`, `tags`, `rules`, `suggestions`, `new_cards`, `matchups`, `pdf_export`, `importing`, `review_flow`; `__init__` re-exports every name, and sets on it reach the submodule that defines the name, so tests patch `services.X`; the ONLY door screens call for library data; one session per call, writers commit),
  `views.py` (pure view builders, no Streamlit: counts/captions, zones, loadout lines, worn state, equipment list, split editor),
  `markup.py` (escaping + pitch dots, no Streamlit), `icons.py` (re-exports `domain/icons.py`, the SVG icons from card data that the PDF shares), `models.py` (view
  dataclasses), `state.py` (session-state keys and accessors), `flow.py` (import flow steps, catches the library's
  errors), `screens/` (drawing only). Keep logic out of `screens/` (omitted from coverage, tested only by AppTest).
- Never put `src` on `PYTHONPATH` when running the app (IDE run configurations included: PyCharm's "Add content
  roots / source roots to PYTHONPATH" must be off). Streamlit's source watcher then watches the whole package and,
  after any save, re-imports `store.models`: SQLModel raises "Table 'deck' is already defined" and the app is
  broken until restarted. The editable install already makes the package importable.
- The screens folder is `screens/`, never `pages/`: Streamlit turns a `pages/` folder next to the entry script
  into page links in the sidebar.
- Startup: `services.open_library()` runs `upgrade_database()` once per DB path (`st.cache_resource` keyed by the
  path, so tests with different tmp DBs don't share it; a raised error is not cached). Every session sees that
  cached result, so the backup toast goes through `services.upgrade_notice()` (hands the backup over once per
  process, taken only after a successful start: a card-data error screen names the backup instead).
  The card database is `st.cache_resource` (keyed by `installed_version()`); the engine is NOT (it is
  `get_engine`'s own per-path cache, which `dispose_engines()` resets in tests). `DatabaseUpgradeError` (incl.
  `UnversionedDatabaseError`), `DatabaseTooNewError` and `services.CARD_DATA_ERRORS` stop the app before the
  sidebar is drawn (their error screen has no sidebar). `_card_database` and `load_old_card_data` apply the
  legality override file (`cards/overrides.py`), read at each load.
- Card data updates (#80): after `services.library()` every run calls `services.apply_card_data()` (a cheap no-op
  when nothing differs, so never cached; spinner only when `decks_need_card_data()`; old versions load through
  `services.load_old_card_data`). Any failure stops the app (`startup.draw_card_update_error`). `_card_database`
  keeps one version (`max_entries=1`). Sidebar button `card_update` sets a `state.CardUpdateRun`;
  `screens/card_update.run` (after the page, spinner in a slot above it) calls `services.update_card_data`, which runs
  `scripts/fetch_cards.py --db <app db>` through the seam `services.run_fetch` (`ui/fetch_runner.py`; tests never
  fetch), keeps the outcome on the run object (a click meanwhile must not fetch twice) and reruns. Failures flash
  `Flash.ERROR`, "up to date" `Flash.FADING` (a `state.FADE_SECONDS` toast; the message is already escaped Markdown).
  `screens/card_update.announce` (skipped while a run is pending) calls `services.take_quiet_card_update`, which
  deletes a pending summary without flagged decks and returns its toast (`card_update_views.fading_message`, three
  short lines: Streamlit clamps a toast to three); after updated or exit 3 with no summary at all it toasts the version.
  The summary box (`ui/card_update_views.py`, pure; `pending_card_update` only reads) is on every page until
  `card_update_dismiss`; `card_update_open_<deck id>` opens a deck through `state.switch_deck`, as the sidebar pick
  does. Both `st.empty` slots in `app.main` are always made,
  so the page keeps its place. The `card_versions` fixture switches sample card data versions.
- Default loadout section (#62, `screens/loadout.py`): slot rows (Hands is one row) with "To sideboard", Sideboard
  equipment with "Wear" or a reason, and "Leave empty" on unanswered pending groups. It is the only equipment control
  of the review; it comes right after the Deck section (deck page: after the header and Deck settings) and is
  read-only on the saved deck page and the "No changes" review. `state.WORN` (a `WornState`) is dropped by
  `flow.stage` and `split_editor._reset` ("Reset all rows"); a move button keeps it; missing means
  `services.initial_worn(base, kept_choice)`. One decklist rule: `base = split_editor.corrected(staged)`, then
  `answer = services.loadout_answer(base, worn, kept_choice)`; `answer.decklist` feeds the diff, counts, split editor,
  Decklist and Confirm. Owner decisions: wearing a sideboard item moves one copy to main, a taken-off main item stays
  as a spare, the worn set is saved as the choice only when it differs from the default (Q1 = A); overflowing groups
  start empty and Confirm waits until each is worn or "Leave empty" (Q2 = A; an all-empty loadout is blocked). A
  pending "modular" group has no row: it is listed apart. Button keys: `wear_<card>_<copy>`,
  `take_off_<row>_<card>_<index>`, `leave_empty_<row>`, `pick_<row>_<card>`. A pending group and a row emptied by
  "To sideboard" show "Pick one" with one inline button per candidate (`SlotRow.pick` / `.options`, label = card name,
  pitch only if names repeat; same `_wear` as "Wear"); "Leave empty" sits right of them on pending groups only.
- Split editor (#63, `screens/split_editor.py`): deck cards only (equipment is the Default loadout's), one
  `st.columns` row per card, no `data_editor`: card + pitch dots, Main, `split_side_<card>` (one copy to the sideboard),
  `split_main_<card>`, Sideboard, `split_reset_<card>` (only when `SplitRow.differs`; a ":orange-badge[moved]" marks
  such a row: columns can't be tinted). `<card>` is `str(CardKey)` (name + pitch). Every button is an `on_click`
  callback writing `state.side_edits()[key]` (read back before each move) (`views.move_one_copy`, ValueError past 0/total), so the heading
  "Main N · Sideboard M" (copies, `views.split_counts`) is current on the same run. "Reset all rows" clears
  `SIDE_EDITS` and the worn state. `SplitRow.default_side` comes from the staged decklist. `SIDE_EDITS` is flat (card key -> sideboard copies of deck cards);
  `views.with_side` keeps its pair argument for the loadout's equipment.
- Review order (#63): both reviews have a Deck section first: "Deck settings" expander (the PDF split mode radio,
  key `review_split_mode`, labels `changes.sync_stage.SPLIT_MODE_TITLES`, disabled with "Only decklist registration pdf
  imports use this." when there is no PDF), the deck changes and info list, then a collapsed "Import log" expander (`services.export_diff`: every card of the export, both reviews);
  then Default loadout, Decklist changes (sync), Check these, and "Main and sideboard" only when `staged.split_mode`
  is not INFER (also the "No changes" expander). The radio calls `flow.choose_split_mode`: it stores
  `state.SPLIT_CHOICE` (a flow key) and re-stages the same target with it, which drops split edits, loadout picks and
  `WORN`; nothing is saved until Create deck / Confirm sync (Cancel drops the choice). `flow.stage` (a new target)
  clears the choice; `stage_again` and the radio keep it. On a new deck's inferred review the split line and notes sit
  under Deck settings. The deck page has Deck settings right under its title and caption.
- Session state holds deck ids and the library's plain data (`ParsedExports`, `DeckChoice`, `StagedSync`,
  chosen `SyncTarget`), never `Deck` rows. `state.drop_flow()` drops the flow keys (incl. the stage and the
  chosen target): after confirm, cancel, a new import, opening a deck, delete, and when the open deck is gone.
- Format step (#40, `screens/choice.py`): a new deck from a PDF alone with `parsed.format` None picks it on the target
  page, never in the review (which only says "(you chose it)", from `StagedSync.format_options`). Nothing saved:
  `flow.pick` sets `state.FORMAT_STEP` instead of staging, and `choice.draw` shows the new-deck-only page while there is
  no `state.CHOICE`. With deck options the "Format" selectbox sits between the radio and the deck picker, enabled only
  for a new deck. `flow.stage(target, fmt)` keeps the pick in `state.FORMAT_CHOICE` (re-stages reuse it);
  a `FormatNeededError` goes back through `pick()`. Both are flow keys, as are the page's widget keys
  (`choice_answer`, `choice_deck`, `choice_format`; preselection written to session state once; `flow.pick` drops them,
  the nicknames page keeps them). An empty `ParsedSummary.legal_formats` (never the options' length) selects the "not legal in any format" warning.
- Fork (#35): `choice_copy` (radio page only, disabled for a sync) and flow key `COPY_CHOICE` (kept by re-stages, cleared
  for a non-new target) feed `stage_sync(copy_from=)`; the review's lines come from `StagedSync.copy_counts`.
- Escaping: anything rendered with `unsafe_allow_html=True` (and every alert) goes through `markup.plain`
  (HTML-escape, then backslash-escape Markdown) BEFORE pitch words become dot spans (`pitch_md`). Widget labels,
  radio options, titles and captions (no HTML there) use `markup.label` (Markdown escape only; an entity would
  show as typed). Both put a word joiner (U+2060) after a colon that opens a Streamlit code (`:fire:`,
  `:material/home:`, `:red[`): the emoji/icon plugins run on parsed text, so neither `\:` nor `&#58;` stops
  them. Other colons (paths, times, URLs) stay untouched, so copied text has no hidden character.
  `selectbox` options and `st.data_editor` cells are plain text: no escaping, and no HTML. User text that starts
  its own Markdown block (the list's "Changes" and "Notes" columns) uses `markup.line_label` ("-" alone would draw a bullet).
- Pitch dots: the setting (`PitchDisplay`, DB table `appsetting` via `services.pitch_display`) is read once per
  run into `state.PITCH_DISPLAY`; `state.dots_on()` reads that, never the DB. Dots only in card listings
  (decklist, review changes, loadout lines, split editor); messages (errors, warnings, deck checks, import
  problems, split notes, every alert) always keep "(red)" (owner decision 2026-11-14): `message_md`/`lines`
  take no dots setting, and card names inside an alert use `names_text`, never `names`/`card_md`. `common.alert`
  is the plain Streamlit alert (alerts can't hold HTML). `data_editor` can't render HTML:
  Radio options fall back to "Name (red)".
- Theme: `.streamlit/config.toml` sets `primaryColor` under `[theme.light]` and `[theme.dark]` (a plain `[theme]`
  color hides the Light/Dark picker), `maxUploadSize = 5` (MB; the 2 MB limit is checked in code, the file is
  never read), `gatherUsageStats = false`.
- Display counts (`views.deck_counts`): Main Cards = main + main-deck equipment (spares included), Sideboard
  Cards = side cards + side equipment + Demi-Heroes; display only, the format checks are unchanged.
- Import Deck page (#126, `screens/importing.py`, `screens/drop_box.py`, pure `import_box.py`): the box is an inline
  `components.v2` component (drop, "Choose file", Ctrl+V; no assets, no network) that sends untrusted plain data; its
  script never draws a name. `import_box.received` checks it and keeps one `ImportItem` per `InputKind` (a new kind,
  #44, is added in `importers` and labeled there; `screens/` stays). `state.IMPORT_ITEMS` / `IMPORT_BOX_ERROR` are not
  flow keys; `state.drop_import_box()` runs from `open_deck`, `flow.cancel` and the sidebar's button. AppTest can't
  drive the component: seed `IMPORT_ITEMS`, or patch `drop_box.mount` / `drop_box.added`. Check the script in a browser.
- AppTest (`tests/ui/test_app.py`): runs the script in this process, so `monkeypatch` on module attributes
  works (e.g. `deck.settings_dropped`, since AppTest can't drive `st.file_uploader`). Dialog buttons are found in
  `app.button`, not `app.main.button`. The delete guard reads `state.DELETE_OPENED_AT`: set it in the past to
  click "Delete permanently". Tests that load the downloaded card data are `slow` (they take the `pinned_card_db`
  fixture to skip without it); the `sample_app` fixture runs the app fast on the tmp DB with the sample cards
  (`services.library` monkeypatched; sample exports from the `text_export` fixture: pyrefly can't resolve imports
  between test modules, so shared test helpers are fixtures). Set `DELETE_OPENED_AT` in the future to test the
  guard. Unit tests of services monkeypatch `services.library` with the in-memory engine and the versioned
  sample cards (`tests/ui/conftest.py`). Flow keys must be in
  `state._FLOW_KEYS`. An autouse fixture sets `sys.argv` to `["app.py"]` (pytest's own argv would be refused
  as unknown arguments); the root `throwaway_state` fixture gives `store.throwaway_db` fresh state in the test's
  tmp folder and records the exit cleanup instead of registering it.
- Script arguments (`ui/options.py`): Streamlit passes what follows `--` as `sys.argv[1:]`
  (`streamlit run .../app.py -- --test-db`). Only `--test-db` exists; any other argument stops the app with an
  error screen. `--test-db` (owner decision): `services.db_path()` passes a temp file as the path ARGUMENT of
  `store.db.resolve_db_path` (argument > env > default stays decided there; no env var is set). The file comes
  from `store.throwaway_db` (once per process, cleanup of dead runs' folders; see its module doc and
  `store/CLAUDE.md`). Never keep process-wide state in a `ui/` module: Streamlit's source watcher evicts
  changed app modules from `sys.modules` on a save, and a re-import resets their globals. Every page, error
  screens included, shows the test-database banner with the escaped path; a temp folder that can't be written
  gives its own error screen.
- Deck identity screens (#61): times are shown in local time by `views.format_modified` ("today, 14:05"; pass `now`
  and `zone` in tests: the machine's zone changes the text), through `DeckSummary.modified`, `DeckView.modified` and
  `services.option_label` (choice list: "Name (Format) · same link · modified ..."). The deck page's rename box is an
  `st.form` (Enter saves) shown when `state.RENAMING` is the open deck's id; its text input key is popped on start,
  save and cancel so a reopened box starts from the stored name. A one-render toast goes through `Flash.TOAST`
  (`st.toast` inside a run that then reruns is lost in AppTest). Tests that paste an export use `import_page()`.
- Worn state (#62, review's Default loadout section): `models.WornState` (worn counts, `left_empty`, pending
  groups as `ConflictView`) is edited with `views.wear/take_off/leave_empty` (ValueError when it doesn't fit) and
  turned into `LoadoutAnswer` (decklist + choice for `confirm_sync`) by `views.loadout_answer`. A worn side item
  moves one copy to main (derived from the worn set, never stored); a taken-off main item stays as a spare; the
  choice is `None` when the final main equipment equips the worn set by itself and no choice was kept.
- Equipment list (#62): `views.equipment_view(decklist, cards, state)` gives `EquipmentView` (`SlotRow`s Hands, Head,
  Chest, Arms, Legs; `SideEntry` per other equipment copy with a reason). Reasons come from card data and the worn
  loadout, never flag text. `DeckView.equipment` is the saved deck's read-only view (`initial_worn` + saved choice).
- Matchup import (#18, `screens/matchup_import.py`, `flow.*_matchups`, `views.matchup_import_view`): page
  `Page.MATCHUP_IMPORT`, reached from the offer box ("Import matchups…", `mi_offer_import`, "Not now"
  `mi_offer_dismiss`) or Deck settings' PDF uploader (`deck.settings_dropped()` is the test seam; key `mi_upload_*`).
  The offer (`state.MATCHUP_OFFER` = deck id + `ParsedExports`) is set by `flow.confirm` AFTER `drop_flow`/`open_deck`,
  only for a new deck whose PDF has matchups; "Not now", opening another deck, a new import, `read_exports` and delete
  drop it. The offer and the stage (`MATCHUP_STAGE`, picks, `mi_*` widgets) are NOT `_FLOW_KEYS`: they must outlive
  `drop_flow`; `state.drop_matchup_import()` pops them and every `mi_*` key. Widget keys carry the stage counter
  (`state.matchup_key`: `mi_heroes_<stage>_<index>`, `mi_pick_<stage>_<index>_<subject>_<card>`); the hero
  preselection is written to session state once in `flow.stage_matchups`, never `default=`. Import is blocked by a hero
  picked twice and by equipment questions of matchups that will be imported (`MatchupImportView.blockers`); the result is
  a one-time `Flash.INFO`. A stale stage offers "Stage again" (the kept PDF) like the sync review.
- Tags tab (#19, `screens/tags.py`, `tag_views.py`, `services.tags_view/set_role_tags/set_core/move_ranked/rename_role_tag`):
  the deck page is `st.tabs(["Deck", "Tags", "Rules", "Matchups"])` under the title, caption and matchup offer (`st.tabs` runs every tab
  body: give each tab's widgets their own key prefix). Every edit saves at once (an `on_change`/`on_click` callback
  calls a service that starts from `current_tags`, applies one domain change and saves, so rankings stay synced); a
  refused edit (`ValueError`/`TypeError`/`IndexError`) is shown via `state.TAG_ERROR`, never a traceback. Keys:
  `tag_core_<card>`, `tag_roles_<card>`, `tag_show_inferred`, `rank_tag`, `rank_up_<card>`, `rank_down_<card>`,
  `rank_rename_open`, `rank_rename_input`. Each run rewrites the checkbox and multi-select state from the stored
  tags before they are drawn, so a refused chip resets by itself. Rows: deck cards and equipment (not the hero or
  Demi-Heroes); rankings list Demi-Heroes too ("-" in Main). A view that can't read the decklist gives `None`.
  Opponent tags (plan 3): tag-first cards (`tag_views.opponent_section`; options = the format's legal heroes plus any
  tagged hero), keys `opp_heroes_<tag>`, `opp_rnbtn_<tag>`, `opp_rnin_<tag>`, `opp_rnform_<tag>` (no key prefix may start another: a tag "input_x" must not collide), `opp_new_name`, `opp_new_heroes`
  ("Add tag" needs a hero). `state._TAG_KEYS` (the Tags tab's per-deck state) is dropped by `state.open_deck`.
- Rules tab model (#19, `rule_views.py`, `services.rules_tab/get_rule/editor_options/save_rule/move_rule/rule_delete_impact/
  delete_rule`; the screen is `screens/rules.py`): general rules; hero rules (#20) go through the same model: `build_rule(hero=)`, `save_rule(plan=)`, `move_rule(hero=)`, `EditorState.plan`, `rule_views.hero_impact_text`, `services.matchup_rules`. A `RuleDraft` holds plain UI
  values; `build_rule` returns the `Rule` or readable messages ("Action 2 (Tag swap): ..."), never pydantic text. Every
  action and swap row has a `uid` that survives moves and removals (key widgets by it). New rules go last
  (`plans.add_rule_last`), an edit keeps id and priority, `move_rule` rewrites every general rule's priority.
  `EditorOptions` come from the saved decklist; a card of the stored rule that is gone stays selectable "(not in the
  decklist)". `loadout.is_loadout_item` / `is_zoneless_modular` are the one definition of the zone, hands and modular lists.
- Rules tab (#19, `screens/rules.py`): the deck page is `st.tabs(["Deck", "Tags", "Rules", "Matchups"])`. The list (`rule_new`, `rule_up_/down_/edit_/del_<id>`) is replaced by the editor while `state.RULE_EDITOR` (`rule_views.EditorState`: rule id or None, `RuleDraft`, editor counter, messages) is set. Widget keys are `redit_<counter>_<rule id|new>_...` plus the action's or swap row's `uid` (never its position); each run `_current` reads every widget into the draft, structural buttons (`_edit` callbacks: move, remove, + card, Add action) read first, so typed input survives. Start values are written once with `_init` (never `value=`). `state.drop_rule_editor()` (Save, Cancel, `open_deck`, `drop_flow`) pops the editor, `RULE_DELETE` and every `redit_` key. Save shows `services.save_rule` messages as one error and keeps the editor. Delete is an `st.dialog` (`rule_del_confirm`, `rule_del_cancel`) driven by `state.RULE_DELETE`. The same editor serves hero rules on the matchup page (`rules.open_editor(deck_id, rule_id, plan)`, `rules.draw_editor`, `rules.close_editor`): `EditorState.plan` (its `hero`) hides "When" and the matches preview, `_save` passes `plan=`, and the Rules tab shows its list for a hero editor. The sample cards have no zone-less modular item, so the AppTest of every action kind leaves that kind to `test_rule_views`.
- Pitch warning settings (#93): `services.pitch_warning/set_pitch_warning`, sidebar "Settings" expander, keys
  `pitch_warn_on`, `pitch_warn_<red|yellow|blue>` and `pitch_warn_<color>_threshold` (collapsed label; disabled while
  the global switch is off). Each run rewrites them from the stored settings; any change saves all seven at once.
- Hero nicknames (#96, `screens/nicknames.py`, pure `nickname_views.py`): `Page.HERO_NICKNAMES`, opened by the sidebar's
  `nickname_open` (`state.open_nicknames` keeps the page for "Back" in `state.NICKNAME_RETURN`), with or without a deck.
  Services `nicknames_view/set_hero_nickname/remove_hero_nickname` (options and refusal checks use the canonical names
  of every card-data hero). Keys start with `nick_` (`nick_back`, `nick_add_form`, `nick_add_hero`, `nick_add_name`,
  `nick_add`, `nick_edit_<hero>`, `nick_remove_<hero>`); `state.drop_nickname_page()` pops them from "Back", `open_deck`
  and `drop_flow`. Each run rewrites the edit fields from the stored list; a refusal (`state.NICKNAME_ERROR`) shows
  once. Streamlit forgets widgets a run doesn't draw: `state.keep_import_widgets()` keeps the target page's picks
  and the matchup import's hero picks while the page is open.
- PDF export model (#23, `services/pdf_export.py` + pure `export_views.py`): `print_needs_attention/set_print_needs_attention`,
  `pdf_settings/save_pdf_settings/reset_pdf_settings` (one saved layout; pitch display and NEEDS ATTENTION are app
  settings, never part of it), `export_view` (counts or `message`; `None` for an unreadable decklist) and `export_pdf`
  (resolves fresh; readable `ValueError`; only `load_weasyprint`'s `OSError` becomes `PdfUnavailableError`; tests patch
  `services.load_weasyprint` / `services.fit_pdf`). What prints is exactly `build_sheets(resolve_all(...))`: services
  never filter (`ExportView.left_out` is `left_out(...)` of the same results, incl. heroes gone from the card data). Sheet headings and the footer's hero are `_hero_namer` labels. Edit settings with `export_views.change_setting` (validates; never `model_copy`).
- PDF export page (#23, `screens/pdf_export.py`): `Page.PDF_EXPORT`, opened by `mlist_export` on the Matchups tab (`state.open_export`). Widget and state keys start with `pdf_` (`state.PDF_PAGE_PREFIX`: `pdf_back`, `pdf_page_size`, `pdf_footer`, `pdf_layout`, `pdf_base_font`, `pdf_min_font`, `pdf_columns`, `pdf_margin`, `pdf_field_<field>`, `pdf_generate`, `pdf_reset`, `pdf_download`); `state.drop_pdf_page()` pops them from "Back to deck", `open_export`, `open_matchup`, `open_deck`, `drop_flow` and `app._draw_pdf_export` (no open deck). Each run rewrites the setting widgets from `services.pdf_settings()`; changes save in `on_change`; a refused one (`state.PDF_ERROR`) opens `pdf_layout` (a state-tracking expander) and shows once. "Match deck statistics" (#72, between the form and Generate; `services.stats_view/add_stat_tag/remove_stat_tag/move_stat_tag`, pure `export_views.stats_view`) edits the deck's list (untouched by Reset): keys `pdf_stat_add`, `pdf_stat_up_/down_/del_<tag>`, refusals in `state.PDF_STATS_ERROR`. The made PDF (`state.PDF_RESULT`, a `GeneratedPdf`) shows only while deck, settings, statistic list (kept as `result.stat_tags`), pitch warning settings (`GeneratedPdf.pitch_warning`; they can change statuses) and hero nicknames (`GeneratedPdf.nicknames`) are unchanged, and is never saved. `PDF_UNAVAILABLE_MESSAGE` is shown unescaped (constant with a code span). Sidebar switch: `needs_attention_toggle`. Matchups left off are listed under the count line, only when there are any (`export_views.left_out_*`). `FIELD_LABELS[SheetField.DECK_SIZE]` is one label for both formats.
- Matchup writes (#20, `services/matchups.py`): `create_matchup` (one hero, empty), `set_matchup_turn_order/set_note/set_fat_deck/set_rule_enabled` (`set_fat_deck(fat=True)` is refused for SAGE), `acknowledge/withdraw_acknowledgment` (fingerprints), `acknowledge_pair/withdraw_pair`, `matchup_delete_impact/delete_matchup` (also deletes the hero's rules), `set_turn_order_default`. Heroes are names; a missing matchup raises `plans.MatchupNotFoundError`.
- Matchup read views (#20, `matchup_views.py`, pure; its dataclasses live there, not in `models.py`; `services.matchups_tab/matchup_page`): `list_row`, `status_reasons` ("N errors", "N unacknowledged warnings"; the note never counts), `note_preview` (the list's "Notes" column: first non-blank line, " …" when cut at 80 characters or more text follows, "-" when blank), `result_view` (Out/In vs `MatchupResult.start`, loadout rows with `changed`/`replaced`, full match deck by pitch), `flag_views` (kinds `error`, `warning`, `stacking` (pair), `fat_deck`, `info`; stacking is classified only via `ResolvedMatchup.stacking`; the fat-deck warning is never "acknowledged"), `turn_choice`/`turn_order_from_choice` (radio strings "default"/"first"/"second"/"no_preference"; words from `order_words`). A loadout needing a choice gives a view with `message`. `st.tabs` runs every tab body, so `matchups_tab` re-resolves every matchup on every run. A matchup whose hero is gone from the card data is a normal row and page with one Error (`matchup_rules` then matches general rules by opponent tags only); `None` is only for an unreadable decklist (its hero).
- Matchups tab and page (#20, `screens/matchups.py`, `screens/matchup.py`): the fourth deck tab lists `services.matchups_tab` (rows with `status_badge`, "Not started (N)" expander, collapsed, with `matchup_views.filter_heroes` on `mlist_filter`); a `message` view shows only the info box. Below it an "Unreleased (N)" expander, collapsed, only when `view.unreleased` is non-empty (empty when the setting is off), with the release dates and the same `mlist_create_<hero>` keys; `matchup_views.split_by_release` with `services.today()` splits the two lists. Rows, `HeroEntry`/`UnreleasedHero` and the page show `label` (`_hero_namer`; filter: label or full name); keys, state and services take the full name `hero`. The sidebar toggle `unreleased_toggle` uses `services.show_unreleased/set_show_unreleased`. Keys `mlist_open_<hero>`, `mlist_create_<hero>`, `mlist_filter`; Deck settings radio `turn_default_<deck id>` (Go first / Go second / No preference, saves at once). "Create" calls `services.create_matchup` then `state.open_matchup(hero)`. The page is `Page.MATCHUP` with `state.OPEN_MATCHUP` (hero name); its widget keys start with `mu_` (`state.MATCHUP_PAGE_PREFIX`). `app._draw_matchup` falls back to the deck page without a deck or hero; `screens/matchup.draw` does too when the matchup or deck is gone. `state.drop_matchup_page()` (pops `OPEN_MATCHUP` and every `mu_` key) runs from `open_matchup`, "Back to deck" (lands on the Deck tab), `open_deck` and `drop_flow` (so the sidebar pick, import start and delete all drop it).
- Matchup page (#20, `screens/matchup.py`): settings (`mu_turn` radio default/first/second/no preference, `mu_fat` (CC only: `MatchupPageView.fat_deck_option`), `mu_note` ("Notes" text area)) save at once in `on_change` callbacks; start values are written once with `_init` (never `value=`) and popped with the page by `state.drop_matchup_page()` (also `state.MATCHUP_DELETE`, `mu_delete_open`). `mu_fat` has two writers: its callback and the flag button `mu_fat_flag`, which sets `st.session_state["mu_fat"]` too. Flags are alerts with a button column: `mu_ack_<fingerprint>`, `mu_pair_<first>_<second>`, `mu_fat_flag`; acknowledged ones sit in an "Acknowledged (N)" expander (`mu_withdraw_<fingerprint>`, `mu_unpair_<first>_<second>`). A refused write goes to `state.MATCHUP_ERROR_KEY` and shows once. Delete is an `st.dialog` (`mu_del_confirm`, `mu_del_cancel`, `on_dismiss` clears the flag) that says how many hero rules and pairs go along; it toasts and returns to the deck. AppTest clean-deck swaps: out `FILLERS[0]` in `SIDE_FILLERS[1]` gives one pitch-curve warning, an add-only swap the fat-deck warning (`test_app.swap_draft`).
- Deleted elsewhere (#107): `on_click`/`on_change` callbacks run before the sidebar notices a deck, matchup or rule
  deleted in another tab, so a callback that writes must swallow the not-found errors; the next draw leaves the
  gone item.
- Dialogs (#102): a click inside `st.dialog` reruns only the dialog (a fragment; AppTest runs the whole script and hides this), so every button that ends a dialog uses `common.dialog_button`; test it with `rerun_spy`.
- Matchup rules section (#20): hero rules (`mu_rule_new`, `mu_rule_on_<id>` toggles saved at once and rewritten from the stored matchup each run, `mu_rule_up_/down_/edit_/del_<id>`) then the matching general rules (toggle only; edited on the Rules tab). A hero editor replaces the section; `drop_matchup_page` also drops it and `RULE_DELETE`. Delete dialog: `mu_rule_del_confirm/cancel`, text `hero_impact_text`.
- Change review (#30, `review_views.py` pure, `services/review_flow.py`, `screens/change_review.py`): `services.confirm_sync` calls
  `submit_sync`; a sync that changes a matchup is stored (`Confirmed.pending`) and the deck page shows a "Review pending"
  banner (`DeckView.review_pending`, `cr_open` opens `Page.CHANGE_REVIEW`) and the sidebar a badge. Every service call
  re-opens the review (`open_review`); choices, fixes and the log are the library's. Keys start with `cr_`
  (`state.CHANGE_REVIEW_PREFIX`, dropped by `drop_change_review_page`); radios are rewritten from the view each run.
  A fix is identified by (kind, replacement card), never an index; the table lists `Review.offered`. A Preserve error
  is per hero and disables `cr_apply`. A stale or unreadable review shows only Discard (`cr_discard` asks first).
- Rule suggestions (#38, #39, `suggestion_views.py` pure, `services/suggestions.py`, `screens/suggestions.py`): the
  Rules tab's expander `draw_section`, the matchup page's info flags (`matchup_rows`/`draw_flags`, keys `mu_sg_`,
  hidden while a hero rule is edited; `OpenSuggestion.plan` makes the preview return there), the post-import box (`state.SUGGESTION_OFFER`, set by `flow.confirm_matchups`) and
  `Page.SUGGESTION`. Keys start with `sg_` (`state.drop_suggestion_page`). The new rule's id is fixed in
  `state.OpenSuggestion`, and Apply sends the preview drawn last (`SUGGESTION_SHOWN`), so a changed deck is stale.
  Dismissals are session state per deck, keyed by the whole suggestion value. The deck page's tabs are keyed
  (`state.DECK_TABS`, `on_change="rerun"`) so a callback can open the Rules tab.
- New card suggestions (#130, `new_card_views.py` pure, `services/new_cards.py`, `screens/new_cards.py`; matching is
  `engine/new_cards.py`): matchups are computed on read, nothing but the card and dismissals is stored. Box on the
  Matchups tab (`nc_` keys), info flags on the matchup page (`mu_nc_`, hidden while a hero rule is edited). "Add rule"
  calls `state.open_matchup` first, then `rules.open_editor(..., start=)` (opening the page drops a hero editor).
- Plans (#41): `state.OPEN_MATCHUP`, `EditorState.plan` and the matchup services take a `PlanKey`; `str(plan)` is the
  bare hero name for a plain matchup, so widget keys carry `str(plan)`. Use `view.hero` for hero facts, `view.plan`
  for the matchup. The "new plan" dialog is `screens/variants.py` (`var_` keys, `state.open_variant`; draw it before
  any early return of its page). The import's plan pick is `mi_plan_<stage>_<index>`, a custom name `mi_name_`.
- Class and tag matchups (#134): the opponent key's name is a target (`domain/targets.parse_target`), so never call
  `cards.get(matchup.hero)` or show `hero.name` raw: use the namer (`title` plus the marker badge, or `label`). The
  dialog is `screens/targets.py` (`tgt_` keys). The import's `mi_use_<stage>_<index>` radio picks which of the heroes
  and `mi_target_` widgets `flow.hero_picks` reads.
