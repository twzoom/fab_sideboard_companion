# Importers: rules and gotchas

Loaded when working in `importers/`. Also read it before changing `tests/importers/` or the import fixtures. The
privacy and "never call Fabrary's API" rules stay in the root `CLAUDE.md`.

- Fabrary text parser (`importers/fabrary/text.py`) is pure; callers must also run `check_cards(export, db)` for
  unknown names and no-color lines on pitched-only cards. Duplicate lines merge with a warning.
- Fabrary PDF parser (`importers/fabrary/pdf.py`) is pure on extracted words (`parse_pdf_pages`; build `PdfWord`s in
  tests). Its "white or red" column (`SheetColumn.WHITE_OR_RED`) needs card data to pick the pitch. Never read or
  quote page-1 text above the equipment table (personal fields); `read_pdf_pages` output must not be stored.
  Sheet names: only " / " splits a Demi-Hero ("X // Y" is one card); "..." means maybe cut (`truncated`). The
  purple card is listed in the blue column: `PURPLE_CARD_NAMES` in `pdf.py` maps it to `Pitch.PURPLE`.
- PDF pitch-dot exports: a change line's pitch is not in its text but in vector circles after it (`PdfPage.dots`,
  read from pdfplumber `curves`); words alone lose it. Build `PdfDot`s in tests (`dots_after` in
  `test_fabrary_pdf.py`). Names the PDF font can't print are images (`PdfPage.images`): the sheet entry is
  `name_as_image` with `name == ""` and `image_box`, resolved by card data (`_pictured_versions`, pitch
  and kind must fit the column) or the text export (PDF-only resolution is on hold: see `docs/fabrary.md`). Any new shape or
  image reading must keep failing loudly on what it doesn't recognise (dots off change lines are errors).
- Fabrary exports to a deck: `importers/fabrary/deck.py` `deck_from_exports(db, text=, pdf=, previous=,
  keep_split=)` -> `ImportedDeck`; errors are `FabraryDeckError(.errors)`. With both exports the text decklist is
  used and the PDF only for its matchups (caller ran `compare_decklists` and `check_cards`). `keep_split` (a deck in
  PDF split mode KEEP; needs `previous`) carries `previous` over with a PDF too: matchup lines are still checked,
  but give neither the split nor size notes. Cut sheet names never prefix-match a
  back face. Every test that loads the pinned card DB (`pinned_card_db` fixture) is marked slow.
- Import facade (`importers/__init__.py`): `parse_exports`/`parse_inputs` then `build_deck(db, parsed, previous)`; all
  failures are `ImportFailed` (alias of `ImportFailedError`) whose `.problems` keep line/page/matchup locations.
  Exports that differ stop the import; `previous` is used without a PDF, or with one when `keep_split`. Don't keep
  `read_pdf_pages` output. `parse_exports` ends with a dry build (no `previous`), so input errors fail at parse and
  `build_deck` only on `previous`; it also gives `ParsedExports.hero_key` (the resolved hero card) for T26b's
  target pick. `stated_format` is the text export's format, None for a PDF alone (an inferred format is not stated).
