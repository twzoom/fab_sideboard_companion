# Fabrary: import sources

Findings from the discovery spike (2026-11-12), done by hand in browser devtools on two decks:

- **Deck 1**: the owner's Zyggy Starlight deck, CC, 22 matchups with notes, sideboard cards and equipment, two
  heads and two 2H weapons in main.
- **Deck 2**: a public Levia, Shadowborn Abomination tournament deck, CC, no matchups, everything in main; it
  contains the Demi-Hero Levia, Redeemed and 2x the 1H weapon Mandible Claw.

Names: Fabrary's "Copy card list" button gives the **card list txt**; its "Print registration sheet" button gives
the **decklist registration pdf**. The tool uses these names in the UI, messages and docs.

Real deck links are deliberately not recorded here or in fixtures: decks get deleted, so links break. Examples use
the placeholder id `01ARZ3NDEKTSV4RRFFQ69G5FAV`.

**Decision (owner, 2026-11-12):** the tool imports from Fabrary's **exports** (pasted card list txt, plus the PDF
export for the one-time matchup import; widened 2026-11-13, see below). It does not call Fabrary's API: the API
is behind a firewall that rejects non-browser clients (see "API" below), and getting around it would mean
impersonating the website.

**Decisions (owner, 2026-11-13):**

- The deck has its own id in the tool; that is its identity. The Fabrary link is optional metadata: stored when a
  Card list txt carries it, never asked for, not unique: several decks may share a link (versions of one
  Fabrary deck). The card list txt's name is stored as the deck's Fabrary name; the deck's own name starts as it
  and a sync never changes the own name.
- One box (the "Import Deck" page) takes a card list txt, a decklist registration pdf, or both, told apart by content. Either export alone is enough.
  Decklist registration pdf only: the deck name defaults to the hero's name. A sync keeps the deck's format. A new
  deck takes the one format the hero is legal in, ignoring bans (`hero_formats`; a SAGE-banned hero maps to SAGE, a
  Living Legend to LL); a hero legal in several formats (CC and LL) or in none leaves the format open, and the user
  picks it from `format_options` (the legal ones, else every format). The "white or red" column and cut names are
  resolved with card data (see below).
- Card list txt and decklist registration pdf together whose decklists differ (`compare_decklists`): the import stops and asks for new exports.
- Import target (the Import Deck page is the only entry point; the open deck never decides): exactly one saved deck
  with the export's hero holding the export's link is synced without asking; with two or more, the user chooses
  among them (most recently modified first and preselected). A link held only by decks with another hero (a sync
  never changes the hero): the only answer offered is a new deck, which takes the link; nothing saved: a new deck;
  otherwise the user chooses "new deck" or a saved deck with the same hero (and the same format when a card list txt
  states it; a decklist registration pdf alone lists every deck with the hero). Without a link match the open deck is
  only preselected in that list. A picked deck with another
  link gets a warning in the review that its link will change.
- Link rule: a deck updated or created from an export with a link takes that link, replacing its own; other
  decks keep theirs.
- A card list txt sync keeps the last approved main/side split. A new deck from a decklist registration pdf infers
  the split from its matchups. A pdf sync asks only when the saved split and the inferred one give different
  decklists, preselecting the deck's PDF split mode (a new deck: keep); keep carries the last approved split over like
  a card list txt sync (the matchups are only checked). A re-dropped PDF's matchups serve only
  that inference (never re-imported).
- A card missing from the card data (e.g. a card from a set newer than the downloaded vault data) fails the
  import with a clear message ("not in the card data"); no provisional fallback. Card names match exactly, or
  loosely (case, accents, quotes, hyphens) when exactly one card matches (owner decision 2026-11-15).
- No request to Fabrary for API access for now (exports only).
- An off-class card in a card list still imports (owner decision 2026-11-17): the deck then shows the card-pool
  error. Fabrary itself doesn't allow off-class cards, so only a hand-edited list has one.

## Card list txt (deck name, format, decklist, link)

Fabrary's "Copy card list" export (the card list txt). Deck 1, shortened:

```text
Name: Current
Hero: Zyggy Starlight
Format: Classic Constructed

Arena cards
1x Balance of Justice
1x Reality Refractor

Deck cards
2x Astral Etchings (red)
3x Restless Coalescence (yellow)
3x Cosmic Duality (blue)

Made with love at the FaBrary
See the full deck @ https://fabrary.net/decks/01ARZ3NDEKTSV4RRFFQ69G5FAV
```

- Header lines `Name:`, `Hero:`, `Format:`; then sections `Arena cards` (equipment, weapons and Demi-Heroes: Deck 2
  lists `1x Levia, Redeemed` there) and `Deck cards`. Where tokens land is unknown; classify each card by card
  data, not by section. The `Name:` line can hold emoji (Deck 2 ends in a flag).
- Card lines are `<n>x <name>` with ` (red|yellow|blue)` for pitched cards; pitchless cards have no color.
- **Main and sideboard are merged**: the counts are the whole decklist. The export doesn't say which cards
  are sideboard.
- Silver Age exports (`tests/fixtures/fabrary/sage.txt`, hero Fai) read exactly `Format: Silver Age`
  (confirmed). Card names can contain colons (`Art of the Dragon: Fire`).
- Living Legend exports read exactly `Format: Living Legend` (`cases/dromai.txt`).
- Parser: `importers/fabrary/text.py` (`parse_text_export`, `check_cards`, `parse_deck_link`). A card line
  without a color is white; whether that is ambiguous (the card only exists pitched) is checked against card
  data by `check_cards`. Duplicate lines are merged with a warning.
- The footer carries the deck link (`See the full deck @ https://fabrary.net/decks/<id>`). The deck id is a
  26-character ULID (Crockford base32, e.g. `01ARZ3NDEKTSV4RRFFQ69G5FAV`). The link is optional
  metadata (stored when present, never asked for); the deck's identity is its own id in the tool.

## Decklist registration pdf (decklist and matchups)

Fabrary's decklist registration pdf ("deck registration sheet"). Deck 1's has five pages.

- **Page 1, registration sheet.** It holds **personal data**: full name, GEM ID, pronouns, plus hero, a "Weapon /
  Equipment" table and deck cards in three pitch columns ("Pitch 0 / Pitch 1 (Red)", "Pitch 2 (Yellow)",
  "Pitch 3 (Blue)"). Like the card list txt, it merges main and sideboard (Deck 1 says "Total cards: 80").
  Never commit an unredacted copy.
- **Pages 2+, "Matchup configurations (Relative to default deck configuration)".** Matchups flow in two columns
  (three with the "denser matchup grid" option, below), sorted by name. Each block is:

  ```text
  Arakni, Marionette            <- matchup name (free text, see below)
  No preference                 <- "Go first" | "Go second" | "No preference"
  60 cards in deck              <- match-deck size of this matchup
  +2x Enigma Chimera (Blue)     <- cards added vs the default (deck cards and equipment)
  -1x Balance of Justice        <- cards removed vs the default (after a thin rule)
  -1x Iris of Reality
  -2x Enlightened Strike (Red)
  -3x Shimmers of Silver (Blue)
  1st bring pierce, 2nd bring flittering    <- the note, plain text (optional, may wrap)
  ```

  Colors are capitalized here (`(Red)`), lowercase in the card list txt. Equipment and weapons have no color.
  A matchup with no changes still has its name, turn order and size lines, followed by the line
  `Cards unchanged` (the Silver Age fixture's "Runeblade"); the parser drops that line. Notes may contain
  typographic quotes (`’`).
- A note whose first line starts like a change (`+2x ...` / `-1x ...`) can't be told apart from a change line: the
  parser reads it as a change. So an unknown card name in a change line (#18) may be the start of a note; say
  so in that error.
- The changes are against the **default** configuration (main deck + default loadout), so they map directly onto
  the spec's concrete swap / add-or-cut rules; equipment lines are loadout changes.
- The PDF has **no deck link, deck name or format**; only the hero, the page-1 decklist and the matchups. A
  registration-pdf-only import infers the format from the hero and names the deck after the hero.
- The "Pitch 0 / Pitch 1 (Red)" column can't tell pitchless from red cards: the parser keeps such entries as
  "white or red" (`SheetColumn.WHITE_OR_RED`) and card data resolves them later by a rule: take
  the one version, pitchless or red, that is not a token; when every such version is a token, the token (dropped
  with a warning, like a token in a card list txt); if several remain, or none, it is an error. In community v8.2.0 the
  only name that existed both pitchless and red was Hyper Driver, whose pitchless version is a token, so it is red.
  The "Weapon / Equipment" table is pitchless. The same name can sit in several columns (Spears of Surreality red
  and blue).
- Layout (Deck 1 and the Silver Age fixture, jsPDF): page 1 has three columns (equipment table filled row by
  row, then one column per pitch) with `N Total ...` lines and "Total cards: N". The pitch rows, the totals and
  "Total cards" move down with the longest column (the Silver Age red column has 19 rows). A longer list
  continues on page 2 without headings (the Cindra fixture: the red column goes on, then the totals and "Total
  cards"); the matchups then start on page 3. An empty pitch column still prints its heading and `0 Total ...`.
  Matchup blocks sit side by side in pairs (left, then right, in name order); names are 14 pt, body text 10 pt.
  Columns start at x 28.3 and 306.1 pt (A4, 595.28 pt wide); a removal line (`-1x ...`) starts about 2.3 pt
  further right. Fabrary's registration PDF has no paper-size option: exports are always A4 (595.28 x 841.89 pt;
  owner, 2026-11-18).
- **Denser matchup grid** (an export option, seen 2026-11-17 on an export that also had pitch as dots): page 1 is
  unchanged; the matchup blocks flow in **three** columns starting at x 28.3, 213.5 and 398.7 pt (column width
  about 168 pt, 17 pt apart; the standard grid's columns are about 261 pt wide with the same gap), filled row by
  row in name order. Names stay 14 pt, body text (turn order, size, changes, notes) is 9 pt, lines 13 pt apart;
  removal lines start 2.1 pt right of their column. Notes wrap at the column width; no change line or name
  wrapped in the export seen (the longest change line was about 107 pt). Pitch dots are the same as in the
  standard grid (4.54 pt, 1.98 pt apart), 2.5 to 3.4 pt after the text. The parser finds the columns from where
  the matchup names start on any matchup page (a gap over 10 pt in a row of names starts the next column; a
  space is 3.5 pt), so both grids read the same way, block order included. Both grids have equal margins, equal
  column widths and a 17 pt gutter, so an N-column grid starts its columns at `margin + i * (width - 2 * margin +
  17) / N`; the name starts of all matchup pages must fit the 2- or 3-column grid (within 3 pt; fewer starts than
  columns are fine), else the page whose names break it fails as an unknown layout (so does a mix of standard
  and dense pages). The rule takes the width from the page itself, so a page of another size is not refused as
  such: it fails only where its name starts miss the grid. A line reaching past the next column's start fails
  too. A change line too long for a dense column is cut with "..." like a sheet name
  ("Time Flies When You're Havi... (red)", "Shifting Winds of the Mystic ... (blue)", seen 2026-11-21):
  `deck._resolve_cut_changes` resolves it to the one decklist card (the txt's, with a card list txt) whose name
  starts with the visible prefix (plain `startswith`, the space before the dots kept) and has exactly the line's
  pitch; an exact name such as "And Again..." wins. None or several fail naming the matchup and the line. A cut
  purple card gets no `PURPLE_CARD_NAMES` mapping (it would need its pitch from the line).
- **Demi-Hero changes (owner decision 2026-11-21):** a matchup may add or cut a Demi-Hero (real Levia export:
  `-1x Levia, Redeemed`), but it never moves: it stays in the Demi-Hero zone, counted on the sideboard side.
  `deck._without_demi_heroes` drops those change lines after the name and decklist checks (an unknown name or a
  Demi-Hero missing from the decklist still fails), before the split inference and size notes; a deck card that
  flips into a Demi-Hero is no Demi-Hero and still moves. `FabraryPdfExport.matchups` keeps the lines as read.
  The matchup size line already excludes Demi-Heroes (the real Levia sizes agree with this).
- **Color word glued to the name** (seen 2026-11-17, standard grid, pitch as text): Fabrary draws the color
  word apart from the name, placed from an estimated width; when the gap is under pdfplumber's 3 pt word
  tolerance the two merge into one word, `-1x Avast Ye!(Blue)` (2.85 pt after "!"). The parser accepts
  `(Red|Yellow|Blue|Purple)` with or without the space before it; any other parenthesized word stays part of the
  name (an unknown card). No card name contains "(" (vault data 2026-11-15), so no real name is cut.
- Demi-Heroes (Deck 2's Levia PDF) are listed in the "Weapon / Equipment" table as "Front / Back", and long names
  are cut with "...": `1 Levia, Redeemed / Blasmophet, Lev...`. The parser splits only on " / " and keeps the
  front face; single cards named "X // Y" ("Arcane Seeds // Life") stay whole. Other names keep the printed
  text; one ending in "..." is marked `PdfCardLine.truncated` ("may be cut": real names such as "And Again..."
  end in dots too), resolved by exact name first, then by a unique prefix. The cut seems to be by length (over 36
  characters: 33 + "..."), not width; "Convulsions from the Bellows of Hell" (36) is complete.
- The purple (pitch 4) card "Soul of Existence" is listed in the "Pitch 3 (Blue)" column. The explicit table
  `PURPLE_CARD_NAMES` in `pdf/models.py` makes it `SheetColumn.PURPLE`, and "(Blue)" or no color in a matchup line
  `Pitch.PURPLE` ("(Purple)" is accepted too). The card list txt writes it `1x Soul of Existence (purple)`
  (confirmed, `tests/fixtures/fabrary/soul_of_existence.txt`); the text parser reads that as `Pitch.PURPLE`.
- Goldfin Harpoon is a yellow card that pitches for 0 (pitchless in the card data), and Fabrary always prints it
  under "Pitch 2 (Yellow)" and "(Yellow)" / yellow dots in matchup lines (owner decision 2026-11-21: not a Fabrary
  bug; real case `marlynn_dense_dots.pdf`, whose matchup cuts it). The explicit table `YELLOW_PITCHLESS_NAMES` in
  `pdf/models.py` makes the sheet entry `SheetColumn.YELLOW_PITCHLESS` (pitch `Pitch.WHITE`) and the change line white;
  every other card keeps the pitch of its column.
- On a continuation page, text without a count continues a name only when it starts where the column's names
  start; anything else (a page number, a header) is an error. Sheet text on a matchup page is an error.
- **Pitch as dots** (an export option, seen 2026-11-14 on two exports): page 1 (and its continuation) is the
  same as in the text style (pitch columns, no dots). Matchup change lines carry **no color word and no glyph**:
  the pitch is drawn after the name as filled vector circles (pdfplumber `curves`, 4.5 pt, 5 path points, no
  stroke), one per pitch point: 1 red `(0.81, 0.07, 0.07)`, 2 yellow `(1.0, 0.93, 0.0)`, 3 blue
  `(0.0, 0.63, 0.9)` (RGB fill), 2 pt apart, starting about 3 pt after the text (once 0.6 pt: the name's width is
  estimated). Equipment and weapons get none. Text extraction returns just `+2x Breaking Point`, so the old parser
  read such lines as pitchless. Purple (Soul of Existence) is unseen in this style. The parser reads the dots
  (`PdfPage.dots`) of each change line: their count is the pitch (more than 4, gaps, dots before the start of the
  line's last word or mixed colors fail; dots may overlap the last word, as Fabrary places them from a kerned
  width estimate: measured gaps 3.2 pt down to 0.6 pt); a color known for another count fails, an unknown color
  leaves the count to decide.
  Dots on any other line, on no line or on the sheet fail ("unknown layout"). Both styles give the same keys
  (fixture `cindra_dots.pdf` parses equal to `cindra_overflow.pdf`).
- **Names drawn as images** (both styles): jsPDF prints text in Times-Roman with WinAnsi (Windows-1252), so
  accented letters such as é, í and ’ print as text, but a name with a letter outside Windows-1252 ("Riches of
  Trōpal-Dhani", ō) is a raster JPEG of the name (drawn by the browser in the user's serif font, about
  quality 85, 4 px/pt: 398x59 px for a 99.5x14.75 pt box) where the text would be; the count stays text. Community
  v8.2.0 had 7 non-ASCII names but only 2 outside Windows-1252: Riches of Trōpal-Dhani (yellow) and Twelve
  Petal Kāṣāya (pitchless equipment); the vault data (2026-11-15) adds α-01, First Cogwarden (a hero). The parser keeps a lone count followed by an image on its line in the same
  column as `PdfCardLine(name="", name_as_image=True, image_box=...)` (never merged).
- **Reading them (owner decision 2026-11-14, after an OCR evaluation):** `parse_pdf_export` reads each such image
  with Tesseract (`tesserocr`, single-line mode, tessdata_fast `eng` model pinned in `data/ocr/`): from the
  image's own JPEG pixels, else a 576 dpi render of the box (288 dpi, the images' own resolution, blurs when the
  box isn't on whole pixels: "Dhani" read as "Dhan1"). The reading goes into `image_text` (ō comes back as o:
  "Riches of Tropal-Dhani"). Card data accepts it only if, after `normalize_name` (accents dropped, casefold,
  curly apostrophes and other dashes made plain, whitespace collapsed), it equals exactly one candidate: a name
  outside Windows-1252 whose version fits the column by pitch and kind (equipment table: equipment, weapons,
  Demi-Heroes; pitch columns: deck cards; never heroes, tokens or back faces). No match (a card newer than the
  card data, or a misreading), several matches, nothing read or an unusable model (missing, wrong hash,
  Tesseract can't start) fail naming page, column and line and ask for the card list txt; never a guess. The
  evaluation (real image + 56 rendered names in 4 serif fonts, incl. 7 made-up "newer" names) gave no wrong
  pick: misses all failed safely. With a card list txt the text decklist is used and `compare_decklists` matches
  the image to the text names (same pitch, outside Windows-1252, not printed as text on the sheet) whose
  normalized name equals the reading; unread (no usable model), to the one such name. A width check against the
  font was left out: the browser's font differs per OS and ō/ṣ have no Times metrics. A matchup change line
  can name its card by an image too (real cases: Riches `-1x (Yellow)`, Kāṣāya `-1x`; the color word or the dots
  follow the image): it is kept as `FabraryMatchup.pictured` (`PicturedChange`: count, sign, pitch, box),
  read in the same OCR session, and resolved by `deck_from_exports` against the decklist (see below). Name text
  plus an image, or two images, on one change line is an error.
  The hero of the vault data's α-01, First Cogwarden is an image in the page-1 Hero field too (the image on the
  Hero row only is read; the OCR model reads the Greek α as "a", which `normalize_name` folds). It is resolved
  to the one hero card whose name matches (`FabraryPdfExport.hero_image_*`, `deck._pictured_hero`).
- Parser: `importers/fabrary/pdf/` (`parse_pdf_export`, `compare_decklists` for the cross-check against the
  Card list txt). It never returns or quotes the personal fields; errors name page, column and line.

### Matchup names are free text

When creating a matchup, Fabrary offers a hero, a class, an archetype ("Aggro" / "Fatigue") or a custom name. The
Decklist registration pdf only has the name. In Deck 1: hero full names ("Arakni, Huntsman"), hero short names ("Hala", "Zyggy"), an
archetype ("Aggro"), several heroes plus a talent ("Fai and Cindra, Draconic"), and turn-order variants of one hero
("Cindra First", "Cindra 2nd"). Mapping (owner decision): match a full hero name, else a unique moniker (text before
the comma) or first word ("Zyggy" for Zyggy Starlight; owner decision 6) among the heroes legal in the deck's format;
anything else is asked, and the user picks **one or more** heroes or one class, talent or tag target for that matchup
(or skips it). A target is preselected when the name, without "?" and trailing turn-order words, is a class, a talent
or an opponent tag; "Aggro", "Fatigue" and "Midrange" otherwise offer a new tag (#134). A name that starts with several
heroes preselects each of them with the words left over as a custom variant, and never gets a target (#136). Each imported
matchup stores its Fabrary name; a re-run skips the names stored before (owner decision 8).

Observed (2026-11-17): an export's archetype matchups were named "Aggro???", "Fatigue???" and "Midrange???" (literal
`?`, probably an icon the PDF font can't print). They are kept as written and go to the choice list like any
other name that isn't a hero.

## Inferring main vs sideboard

Neither export marks the sideboard, so the first import infers the split from the PDF matchups and shows it for
confirmation (owner decision 2026-11-12). Per card key:

1. `side = max(adds of that key over all matchups)`, `main = total - side`. A card a matchup adds must have been
   in the sideboard; one that is only ever cut was in main.
2. Check with the sizes: for every matchup, `size - added deck cards + removed deck cards` is the default
   match-deck size, so it must be the same for all matchups and equal the inferred main deck-card count. A gap of
   `k` means `k` sideboard deck cards no matchup ever brings in: say so and ask the user to mark them.
3. Sideboard **equipment** that no matchup brings in can't be detected (equipment isn't in the size). The
   confirmation screen lets the user move it.

On Deck 1 this is exact: Astral Etchings 2, Enigma Chimera 3, Shimmering Mirage 3, Phantasmal Footsteps 1 and
Crown of Reflection 1 in the sideboard; every matchup gives a default size of 63 = 71 deck cards - 8. Without a PDF,
everything starts in main. On later syncs from a re-pasted card list txt the last approved split carries over, and
only new or changed cards are asked about (added copies go to main; removed copies come out of the sideboard
first, then main: 2 main + 1 side, now 2 copies, is 2 main; owner decision 2026-11-13); a sync from a new PDF
export infers the split again and proposes the differences as staged changes (owner decision 2026-11-13), unless
the decklist registration pdf has no matchups: then the last approved split carries over and the review says so (owner decision
2026-11-17).

Implementation: `importers/fabrary/deck.py` (`deck_from_exports`). A matchup line naming an unknown card, a card
not in the decklist, more copies than the decklist has, or more cuts than main can hold fails the import (the line
may be the start of a note). A gap is reported as a `SplitNote` (`UNUSED_SIDEBOARD`); matchup sizes that don't give
one default at or below the inferred main count are reported as `SIZE_MISMATCH`, not an error
(owner confirmed 2026-11-13).

**Main-deck size is free.** Players build mains under 60 (add when siding), at 60 (swap) or over 60 (trim);
Deck 1's main is 63 deck cards with two heads and two 2H weapons. Only the resolved matchup decks are size-checked,
never the default.

## API (reference only, not used)

Kept in case Fabrary grants access later.

- **Endpoint:** AWS AppSync GraphQL, `POST https://42xrd23ihbd47fjvsrt27ufpfe.appsync-api.us-east-2.amazonaws.com/graphql`.
- **Auth:** header `x-api-key: da2-...`, a public key served to every visitor inside the site's main bundle
  (`https://fabrary.net/assets/index-<hash>.js`, as `aws_appsync_apiKey`). It is not the user's login, but AppSync
  keys expire. Public decks load logged out.
- **Firewall:** the same request from a script (the key plus a plain user agent, no browser `Origin`) gets
  `403 {"errorType": "WAFForbiddenException"}`, both for an introspection query and for a minimal `getDeck`
  (2026-11-12). Only browser traffic from fabrary.net is let through.
- **Deck query:** `getDeck(deckId: ID!)` returns everything in one response (~300 KB, mostly card prices from
  `printingsWithPrices`; a client could ask for far fewer fields):
  - deck: `deckId`, `name`, `format` ("Classic Constructed"), `heroIdentifier` (slug), `visibility`, `notes`,
    `preferredTurnOrder`, `matchupsCount`, `createdAt`, `updatedAt`.
  - `deckCards[]`: `cardIdentifier` (slug, e.g. `enigma-chimera-blue`), `quantity` (main), `sideboardQuantity`,
    `maybeQuantity`, `tokenQuantity`, and `card` with `name`, `pitch` (`null` for pitchless), `types`, `subtypes`,
    `classes`, `talents`, `legalFormats`, `bannedFormats`, `oppositeSideCardIdentifier` (Levia, Redeemed ->
    `blasmophet-levia-consumed`).
  - `matchups[]`: `matchupId`, `name`, `heroIdentifiers` (a list, or `null` / `[]` for class, archetype or custom
    targets), `notes` (HTML, e.g. `<p>...</p>`), `preferredTurnOrder` (`First` / `Second` / `NoPreference`).
  - Per-matchup counts live on the card: `deckCards[].matchupQuantities[] = {matchupId, quantity,
    sideboardQuantity}`. A missing entry means "as default". An entry keeps the card's total
    (`quantity + sideboardQuantity` never changes), and some entries just repeat the default.
- **Quirks:** `sideboardQuantity` / `maybeQuantity` can be `null` (treat as 0); `hasNotes` is unreliable
  (`false` on a deck whose matchups have notes); the site also loads `content.fabrary.net/info/cards-<version>.json`
  (its card list, ~12 MB) and per-card price queries.
- **So:** open question 1 (matchup notes and loadout changes) is answered: notes come with matchups, and equipment
  changes are ordinary per-matchup counts. Open question 4: main vs sideboard is `quantity` vs
  `sideboardQuantity`; there is no separate "default loadout" marker, equipment is simply in main or side.

## Test fixtures and privacy

- Captures (HAR files, the raw `getDeck` JSON) contain user ids, and HARs can hold more. They stay out of the repo.
- Fixture card list txts get the placeholder deck id in their footer instead of the real link.
- Someone else's public deck exports without its sideboard information, so its PDF has no matchups to infer a
  split from: on a first import everything starts in main and the user moves sideboard cards by hand.
- Fixture PDFs must have the name, GEM ID and pronouns removed (re-export with those profile fields blank, or
  redact) before they are committed.
- `cindra_dots.pdf` is put together, not exported: pages 1-2 of the committed `cindra_overflow.pdf` and page 3
  (matchups only, no personal data) of the owner's dot-style export of the same deck, joined with pypdfium2
  (`PdfDocument.import_pages`, Producer "PDFium"). Checked before committing: page 1's header equals the redacted
  fixture's, and none of the source's personal values occur in the file's text, streams or metadata.
- `name_images.pdf` and `name_image_unknown.pdf` are synthetic one-page sheets (hero Cindra, 6 cards, blank
  personal fields, no /ID, Producer "fab-sideboard-companion synthetic test fixture") written by a scratch
  script: Times-Roman text laid out like Fabrary's sheet plus JPEG images. The yellow "Riches of Trōpal-Dhani"
  image in `name_images.pdf` is the real image stream from an owner's export (only that stream: JFIF + sRGB
  profile, no EXIF or comments); "Twelve Petal Kāṣāya" and the made-up "Riches of Trōpal-Dhanu" (in
  `name_image_unknown.pdf`) are rendered in Liberation Serif at 4 px/pt, JPEG quality 85. Checked before
  committing: none of the source export's personal values occur in the bytes, and no links or ids.
- `cases/` holds real exports of the owner's decks (`<deck>_<grid>_<pitch style>.pdf` plus `<deck>.txt`), re-exported
  with the profile fields blank; the txts carry the placeholder id. Each PDF has `<pdf stem>.expected.json` with an
  outcome for `pdf` (alone) and `pdf+txt`: hero, format, card total (the spec's decklist total, taken from the txt,
  never from the parser), matchup count, or an expected error substring. `test_fabrary_cases.py` imports every case
  through the facade; cases that fail today are listed once in its `XFAILS` table (strict, with the cause). To add a
  case: copy the files in, run the privacy tests (they discover every PDF and txt), write the expected file. Matchup
  names and notes are the owner's own text and are not checked. A `pdf` outcome whose format is open gives
  `"format": null` with `format_options`.
- `cases/dromai.txt` and `cases/dromai_decklist_only.pdf` are a Living Legend deck (Dromai, Ash Artist, 80 cards, no
  matchups): the PDF alone infers LL.
