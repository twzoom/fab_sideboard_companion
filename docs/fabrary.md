# Fabrary: import sources

Names: Fabrary's "Copy card list" button gives the **card list txt**; its "Print registration sheet" button gives the
**decklist registration pdf**. The tool uses these names in the UI, messages and docs. Examples use the placeholder
deck id `01ARZ3NDEKTSV4RRFFQ69G5FAV`; real deck links are never recorded.

## Decisions (owner)

- The tool imports Fabrary's **exports** only. It does not call Fabrary's API: a firewall rejects non-browser clients,
  and getting around it would mean impersonating the website. No request to Fabrary for API access for now. The
  collection of public decks (below) keeps to this.
- The deck's own id is its identity. The Fabrary link is optional metadata: stored when a card list txt carries it,
  never asked for, not unique. The txt's name is stored as the deck's Fabrary name; a sync never changes the own name.
- Either export alone is enough; both together whose decklists differ stop the import. The target pick, the link rule
  and the split rules of a sync are in `changes/sync_target.py` and `changes/sync_stage.py`; the user flow is in
  `docs/spec.md`.
- A decklist card missing from the card data fails the import; no provisional fallback (a matchup line naming one is
  left out, with a warning). An off-class card still imports (only a hand-edited list has one) and shows the card-pool
  error.

## Card list txt

```text
Name: Current
Hero: Zyggy Starlight
Format: Classic Constructed

Arena cards
1x Balance of Justice

Deck cards
2x Astral Etchings (red)

Made with love at the FaBrary
See the full deck @ https://fabrary.net/decks/01ARZ3NDEKTSV4RRFFQ69G5FAV
```

- `Arena cards` holds equipment, weapons and Demi-Heroes. Where tokens land is unknown: classify cards by card data,
  not by section. The `Name:` line can hold emoji.
- Pitched cards end in ` (red|yellow|blue)` (`(purple)` for Soul of Existence); pitchless cards have no color.
- **Main and sideboard are merged**: the counts are the whole decklist.
- `Format:` reads `Classic Constructed`, `Silver Age` or `Living Legend`. Card names can contain colons.
- The deck id in the footer link is a 26-character ULID (Crockford base32).

## Decklist registration pdf

Always A4. It has no deck link, deck name or format.

- **Page 1** holds **personal data** (full name, GEM ID, pronouns) plus the hero, a "Weapon / Equipment" table and
  deck cards in three pitch columns ("Pitch 0 / Pitch 1 (Red)", "Pitch 2 (Yellow)", "Pitch 3 (Blue)"), main and
  sideboard merged. A long list continues on page 2 without headings. An empty column still prints its heading.
- **Matchup pages** flow in two columns, or three with the "denser matchup grid" option, sorted by name. A block:

  ```text
  Arakni, Marionette            <- matchup name (free text)
  No preference                 <- "Go first" | "Go second" | "No preference"
  60 cards in deck              <- match-deck size
  +2x Enigma Chimera (Blue)     <- cards added vs the default (deck cards and equipment)
  -1x Balance of Justice        <- cards removed vs the default (after a thin rule)
  1st bring pierce, 2nd bring flittering    <- note, plain text (optional, may wrap)
  ```

- Colors are capitalized here, lowercase in the txt; equipment has none. A matchup without changes has the line
  `Cards unchanged`. A note whose first line starts like a change can't be told apart from a change line.
- A note keeps its typed line breaks (a blank line is a double gap), and Fabrary wraps long lines greedily at the
  column width (normal grid 10 pt text, dense grid 9 pt and narrower columns). The importer joins those wraps and
  keeps the typed breaks (`importers/fabrary/pdf/notes.py`).
- Changes are against the default configuration (main deck + default loadout).
- Grid geometry, wrapped and cut lines, pitch printed as dots, and names jsPDF draws as images (letters outside
  Windows-1252; read with OCR, never guessed: owner decision) are documented in `importers/fabrary/`.
- Long names are cut with "..." (apparently over 36 characters), while some real names end in dots too.
- A Demi-Hero is listed in the equipment table as "Front / Back"; "X // Y" is one card.
- Owner decisions: a matchup may add or cut a Demi-Hero, but it never moves (it counts on the sideboard side, and the
  matchup size excludes it). Goldfin Harpoon, a yellow card pitching for 0, is printed as yellow: not a Fabrary bug.

### Matchup names are free text

Fabrary offers a hero, a class, an archetype ("Aggro" / "Fatigue") or a custom name; the pdf only has the name. Seen:
full and short hero names, several heroes plus a talent ("Fai and Cindra, Draconic"), turn-order variants ("Cindra
2nd"), aliases with a custom name ("Mario: Anthony"), archetypes printed with `???` (probably an icon the font can't
print). Owner decision: read what clearly starts with one hero legal in the deck's format (or a class or talent) as a
plan; the rest import without a hero, under their Fabrary name (`changes/matchup_import.py`). Nothing is asked.

## Main vs sideboard

Neither export marks the sideboard. The first import infers it from the PDF matchups and saves the deck without a
review: per card, `side` is the most copies any matchup adds; the matchup sizes then check the main count.
Sideboard equipment no matchup brings in can't be detected, except an untouched card that rivals a cut one for a
one-item zone (head, chest, arms, legs): the cut one is main, the rival sideboard. Hands and modular items stay as
they are. Without matchups everything starts in main. A txt sync
keeps the approved split (added copies go to main, removed ones leave the sideboard first; owner decision). **Main-deck
size is free:** only resolved matchup decks are size-checked, never the default.

## Collecting public decks

`scripts/crawl_fabrary.py`. The suggested sideboard plans (`docs/spec.md`) are scored against real plans, which come from
other players' public decks. A public deck's decklist registration pdf carries its matchups (checked by the owner), so the
existing importer reads it.

Owner decisions:

- The owner exports the pdfs by hand in their own browser; `watch` does the rest. The automated crawl (`run`) is not used
  unless Fabrary agrees: the login of its Chrome was ended soon after the first tries, which may be Fabrary refusing it.
- The script is no part of the installed app, runs on its own and never while a player imports a deck.
- It uses the pdf export only. The Fabrary API stays unused: the script sends it no request of its own and reads none of
  the responses the opened pages get. It never hides that a browser is automated: if Fabrary refuses it, it stops.
- It keeps only decks whose inferred split is exact: the computed size of every matchup equals the size Fabrary prints
  for it.
- The exported pdf is never kept, and is made with its name, GEM ID and pronouns fields empty. Of page 1 only the hero and
  the cards are read; personal data is never stored.
- The decks are used for scoring and for fitting weights. A part is held back from the fitting; the split goes by deck
  author and hero, never deck by deck, so near-copies of one deck don't land on both sides.
- Nothing committed holds deck links, ids, author names or personal data.
- The decks go into the scoring set, a private folder outside the repo (`docs/README.md` "Scoring set"), which holds none
  of these either.

**By hand:**

1. `just crawl-fabrary watch`. It lists the heroes by how many decks they have and waits. Ctrl+C stops it.
2. On Fabrary's public decks choose Classic Constructed, Matchups and an "Updated" range that starts after the last set
   release (`watch` prints the day). Take one deck per author and hero: the pdf names no author, so the script can't keep
   an author's decks in the same part.
3. Per deck: "Deck actions", "Print registration sheet", tick "Matchups", leave the name fields empty, "Generate PDF".
   `watch` says what became of it and deletes the pdf.
4. At the end: `just crawl-fabrary finish`, then `just crawl-fabrary status` for the counts.

`watch` uses only pdfs made in the downloads folder (`--downloads` for another) while it runs, and only registration
sheets as Fabrary made them, with no field filled in but the hero, of Classic Constructed decks with matchups. It deletes
each one it used, so don't export your own decks meanwhile. Any other file is left alone, a player's own sheet for a
tournament included. The pdf has no update date; the day of the last set release (or `--since`) is stored. It doesn't
state its format either: a deck is refused when its hero can't be played in Classic Constructed or its cards are Silver
Age's.

**What is kept:** decks with an exact split and plans that change a card against 10 or more different heroes. Decks with 5
to 9 wait; `finish` gives a hero with fewer than 3 decks in the set the best of them, up to 3. A deck equal to one of the
set isn't added again. A deck with a card the card data doesn't know is reported, and read when it comes again after a
card data update. Matchups whose name isn't clearly one opponent are left out, as for every deck of the set.

**What is remembered:** `scoring-set-crawl.json` beside the set, with a salted hash per deck (never an id) and the waiting
decks. Delete it to start over. Keep a set of your own (`--folder`) outside a checkout: git doesn't ignore this file. The
terminal output names decks by a number.

**The automated crawl** (only if Fabrary agrees; Chrome must be installed and the computer stay awake):

1. `just crawl-fabrary login` opens an ordinary Chrome window with a profile of its own: sign in to Fabrary there, then
   close the window (on a Mac, quit that Chrome). Signed out, Fabrary refuses deck pages. The profile is in
   `fabrary-crawl` in the user data folder and holds the login: delete that folder to remove it.
2. `just crawl-fabrary run`, for a try with `--limit 5`. It opens a page a minute (`--pace SECONDS`, 30 at least). Ctrl+C
   stops it; the same command goes on and skips the decks it visited. A deck whose page fails in 2 runs is dropped. At the
   end of the list it does what `finish` does.

It visits public Classic Constructed decks with matchups, updated since the last set release. It opens `/decks`,
`/decks/<id>` and `/login`: robots.txt allows every path to clients it doesn't name (checked; check it again before
opening another path). The site shows only "last month" and the like, so the crawl takes the earliest day that can mean,
and skips and counts the decks that may be older.

## Test fixtures and privacy

- Captures (HAR files, raw API JSON) contain user ids; they stay out of the repo.
- Fixture card list txts get the placeholder deck id in their footer.
- Fixture PDFs must have the name, GEM ID and pronouns removed (re-export with those profile fields blank, or redact)
  before they are committed.
- Provenance: `cindra_dots.pdf` is joined with pypdfium2 from pages 1-2 of the committed `cindra_overflow.pdf` and the
  matchup page of the owner's dot-style export (checked: page 1's header equals the redacted fixture's).
  `name_images.pdf` and `name_image_unknown.pdf` are synthetic sheets written by a scratch script (no /ID, their own
  Producer);
  the yellow "Riches of Trōpal-Dhani" image is the real image stream of an owner's export (JFIF + sRGB profile only),
  the other images are rendered in Liberation Serif. Checked before committing, as for any such file: none of the
  source export's personal values occur in its text, streams or metadata, and no links or ids.
- `public_decks.html` is the page of public decks (its `main` element), cut down to its elements, roles and update texts:
  every deck and author link is a placeholder, every name is replaced ("Updated Deck Tech (Copy)" is made up, for the
  trap it is).
- `cases/dromai*` is the Living Legend case: the PDF alone infers the format.
- `long_notes.pdf` is an owner's export (profile fields blank, normal grid) whose notes hold typed line breaks, blank
  lines and card lists beside Fabrary's own wraps: the note-joining tests read it. The players' names in its matchup
  names were replaced in the file's text with placeholders of the same length (`P01xxxx`, ...), so its offsets hold.
- `cases/` holds real exports of the owner's decks (`<deck>_<grid>_<pitch style>.pdf` plus `<deck>.txt`), exported
  with the profile fields blank. Each PDF has `<pdf stem>.expected.json` with an outcome for `pdf` and `pdf+txt`: hero,
  format (`null` with `format_options` when open; a CC-and-LL hero's follows its matchup heroes, `inferred_format`), card
  total (taken from the txt, never from the parser), matchup count, or an expected error substring. Matchup names and
  notes are the owner's own text and are not checked. To add
  a case: copy the files in, run the privacy tests (they discover every PDF and txt), write the expected file. Cases
  that fail today are listed once in `XFAILS` in `test_fabrary_cases.py` (strict, with the cause).
