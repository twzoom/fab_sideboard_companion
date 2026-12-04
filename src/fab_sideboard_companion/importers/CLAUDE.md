# Importers: rules and gotchas

Loaded when working in `importers/`. Also read it before changing `tests/importers/` or the import fixtures. The
privacy and "never call Fabrary's API" rules stay in the root `CLAUDE.md`.

- Fabrary text parser (`importers/fabrary/text.py`) is pure; callers must also run `check_cards(export, db)` for
  unknown names and no-color lines on pitched-only cards. Duplicate lines merge with a warning.
- Fabrary PDF parser (`importers/fabrary/pdf.py`) is pure on extracted words (`parse_pdf_pages`; build `PdfWord`s in
  tests). Its "white or red" column (`SheetColumn.WHITE_OR_RED`) needs card data to pick the pitch. Never read or
  quote page-1 text above the equipment table (personal fields); `read_pdf_pages` output must not be stored.
  Sheet names: only " / " splits a Demi-Hero ("X // Y" is one card); "..." means maybe cut (`truncated`).
  Matchup change names are cut the same way in the dense grid ("Havi... (red)"): `deck._resolve_cut_changes`
  takes the one decklist card with that plain prefix (trailing space kept) and exactly the line's pitch, after the
  exact name (a real "And Again..."); a cut purple name gets no `PURPLE_CARD_NAMES` mapping.
  A matchup add/cut of a Demi-Hero is no move (owner decision): `deck._without_demi_heroes` drops it after the
  known/in-decklist checks (`pdf.matchups` stay as read); flip cards (`flips_to_demi_hero`) still move. The
  purple card is listed in the blue column: `PURPLE_CARD_NAMES` in `pdf.py` maps it to `Pitch.PURPLE`.
  Goldfin Harpoon (yellow, pitches 0: pitchless) is listed under yellow: `YELLOW_PITCHLESS_NAMES` makes it
  `SheetColumn.YELLOW_PITCHLESS` and its yellow change lines `Pitch.WHITE` (owner decision); no other card.
- Matchup columns: 2 (standard) or 3 ("denser matchup grid"), never split at a fixed x: `_grid` takes them
  from where the matchup names start on any matchup page; words, dots and images go to the last column starting
  at or before their x0. The starts of all pages must fit one 2- or 3-column grid (`_grid_size`: margin, equal
  columns, 17 pt gutter), else the page that breaks it fails; a line reaching into the next column fails too.
  Error places say "left/(middle/)right column" from the fitted grid. A matchup name drawn entirely as an image
  gives no name-size word, so its column start can be missed (it still fails loudly, with less clear messages).
  Test pages: `matchup_page` (standard), `dense_page` (3 columns, 9 pt).
  A change line's color word may be glued to the name (`Ye!(Blue)`): `pdf._split_color`, not `text.split_color`.
- PDF pitch-dot exports: a change line's pitch is not in its text but in vector circles after it (`PdfPage.dots`,
  read from pdfplumber `curves`); words alone lose it. Build `PdfDot`s in tests (`dots_after` in
  `test_fabrary_pdf.py`). Any new shape or image reading must keep failing loudly on what it doesn't recognize
  (dots off change lines are errors).
- Names the PDF font can't print (a letter outside Windows-1252: `name_images.printed_as_text`) are images: the
  sheet entry is `name_as_image` with `name == ""` and `image_box`. `parse_pdf_export` reads it with OCR
  (`name_images.read_image_names`: the JPEG stream's own pixels, else a 576 dpi render; 288 dpi blurred a
  digit in) into `image_text`, or leaves `image_text=None` + `image_problem`; it never raises for OCR.
  `parse_pdf_pages` alone does no OCR. Resolution (`deck._pictured_versions`): candidates are non-WinAnsi names
  fitting the column's pitch and kind; the reading must equal exactly one after `normalize_name` (accents,
  case, apostrophes/dashes, spaces), else fail naming page/column/line. Never guess, never fuzzy-match. With a
  Card list txt `compare_decklists` uses the reading as a cross-check (unread: the one such text name).
  A matchup change line with an image name is a `PicturedChange` in `FabraryMatchup.pictured` (not `changes`;
  one image after the count, then only a color word or dots after the image; an image on any other line, or
  next to no line, fails; `parsed.pdf` keeps them unresolved, only `deck_from_exports` resolves them): OCR'd with the sheet images, and `deck._resolve_pictured` (after
  `_resolve`, so txt mode works) turns it into a `MatchupChange` if the reading equals exactly one decklist
  name of the line's pitch (`normalize_name`, non-WinAnsi names only), else fails naming page/matchup/line.
  A hero printed as an image (α-01): `hero == ""` plus `hero_image_box` (the image on the Hero row only; never
  other page-1 images or text), OCR'd into `hero_image_text`; `deck._pictured_hero` needs exactly one non-WinAnsi
  hero matching after `normalize_name` (which folds Greek α to "a": the English OCR model can't output it).
  `compare_decklists` takes the txt hero when the reading equals it or the image is unread;
  `ParsedExports.hero` is then the resolved card name.
- OCR model: `data/ocr/eng.traineddata`, committed (`-text`), pinned only in `data/ocr/model.sha256`
  (`check_model` hashes it before every use; `scripts/fetch_ocr_model.py` restores it). tesserocr is a native
  library imported only in `name_images._start_tesseract` (never at module level: a broken install must fail
  only an import with an image name); its stubs type the `PSM` members as `...`. Readings vary a little by
  render: compare normalized names in tests, never raw OCR text.
- Fabrary exports to a deck: `importers/fabrary/deck.py` `deck_from_exports(db, text=, pdf=, previous=,
  keep_split=, fmt=)` -> `ImportedDeck`; errors are `FabraryDeckError(.errors)`. With both exports the text decklist is
  used and the decklist registration pdf only for its matchups (caller ran `compare_decklists` and `check_cards`). `keep_split` (a deck in
  PDF split mode KEEP; needs `previous`) carries `previous` over with a PDF too: matchup lines are still checked,
  but give neither the split nor size notes. Cut sheet names never prefix-match a
  back face. Every test that loads the downloaded card DB (`pinned_card_db` fixture) is marked slow; the
  `db_without_soul` fixture stands in for card data older than an export. `pdf_card_db` (`tests/conftest.py`) is
  the real data with Cindra and Kunai of Retribution made CC legal (she became a Living Legend; the Cindra and
  name-image fixtures are CC decks, and tests about reading those PDFs use it).
- Format: the card list txt's, else `fmt` (the sync target deck's, or the user's pick; ignored with a txt), else the
  hero's one legal format ignoring bans (`deck.hero_formats`), else open: `ImportedDeck.format` is None and
  `.format_options` (`deck.format_options`: the legal formats when several, every format when none) holds the
  choices. Nothing else in the build depends on the format, and no hero fails it for its legality.
- `ImportedDeck.matchups`: the PDF's matchups as the split inference saw them (resolved keys, no `pictured`, no
  Demi-Hero lines; `()` without a PDF). `importers/fabrary/matchups.py` `map_matchup_names(names, heroes)` maps a
  name to a hero by full name, else by a short name one hero has (`short_names`: the moniker, i.e. text before the
  comma or a comma-less name whole, and its first word, owner decision 6; `loose_name`); every other name, and all
  names reaching the same hero, go to `unmapped` (by PDF index; `shared` holds the hero they reach).
- `matchups.draft_matchup(matchup, DraftDeck, choice=)` -> `MatchupDraft | LoadoutQuestion`: deck-card lines are one
  `ConcreteSwap`; equipment/weapon lines change the POOL (main equipment + adds - cuts), never "remove from the
  loadout". The pool's loadout starts from the default (`_Settler`): a slot keeps the default's item while it is
  in the pool, added items win, a cut item's slot is refilled from the pool, a slot the default left empty stays
  empty unless an item was added for it (a saved choice leaving Greaves out must hold); hands are one set
  (`loadout.maximal_selections`, most added then most default items). Two equal candidates: `LoadoutQuestion`,
  answered with the whole pool loadout as `choice` (must pick in every conflict). Actions: modular removals,
  zones, hands, modular wears. No equipment lines, no loadout actions. Fat deck: CC/LL over 60. Lines that no longer
  fit (owner decision 7), on net deltas per card: a card not in the decklist is left out, a cut beyond main or an
  add beyond the sideboard is reduced; each is one `MatchupDraft.warnings` message, stored as
  `Matchup.import_warnings` (a WARNING `matchup.import_adjusted` per line, `engine.matchup`).
- Card names (owner decision 2026-11-15): exact name first, else a loose match (`cards.names.loose_name`: case,
  accents, quotes, hyphens) when exactly one card name matches (`CardDatabase.by_name`; `find` for a key). Text
  lines, heroes, sheet names and matchup changes all resolve that way and use the card's own key.
- Import facade (`importers/__init__.py`): `parse_exports`/`parse_inputs` then `build_deck(db, parsed, previous)`; all
  failures are `ImportFailed` (alias of `ImportFailedError`) whose `.problems` keep line/page/matchup locations.
  Exports that differ stop the import; `previous` is used without a PDF, or with one when `keep_split`. Don't keep
  `read_pdf_pages` output. `parse_exports` ends with a dry build (no `previous`), so input errors fail at parse and
  `build_deck` only on `previous`; it also gives `ParsedExports.hero_key` (the resolved hero card) for the sync's
  target pick. `stated_format` is the card list txt's format, None for a decklist registration pdf alone (an inferred
  format is not stated); `ParsedExports.format`/`format_options` are the dry build's (stated or inferred, else None
  and the choices). `build_deck(..., fmt=)` passes the format on.
- Tests that only read a parsed fixture PDF use the session `pdf_export(path)` fixture (`tests/importers/conftest.py`, one
  parse per file, frozen result); tests of the read paths (path, bytes, file) call `parse_pdf_export` themselves.
- `suggest_plan(name, heroes, every)` (#41, #136) prefills heroes and plan from a matchup name; it guesses only and
  never raises. `listed` is set only for 2+ heroes (`every`, all hero cards, names the non-legal ones there; "The"
  alone is never one); a one-hero name looks at `heroes` only.
