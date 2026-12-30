# Card data

The card database is Legend Story Studios' official [card vault](https://cardvault.fabtcg.com) card data CSV
("Download Card Data": `https://d1pn9y8e99aays.cloudfront.net/public_card_data.csv`; owner decision). Legality, bans
and release dates are built at the same time from LSS's card legality policy pages and the vault's products list. Card
data is never edited by hand; legality is corrected in a local override file.

## Fetching

```sh
uv run fab-sideboard fetch-cards   # --db PATH (another deck library), --no-apply (only download),
                                       # --full-products (the whole products list, ignoring the cache)
```

- fabtcg.com answers plain clients with 403, so its two policy pages are fetched with a browser User-Agent (owner
  decision); the CSV (about 34 MB) and the products list use a plain one. All of it is untrusted data, only parsed.
- There is no degraded mode (owner decision): when a page can't be fetched or read, or a name on it matches no card,
  the fetch fails and the data already on disk is kept. There is no fallback for a refused client either.
- Everything under `data/cards/` is gitignored; the URLs always serve the latest data, so nothing is pinned. Data
  identical to a version on disk keeps that version. Keep the older version folders: the card update summary compares
  against them (without them it lists no card changes and counts every current flag of those decks as new).
- After a successful fetch the script moves every deck of the deck library to the new version at once, with no review
  (owner decision), and prints a summary. The library is `--db PATH`, else the app's (`FAB_SIDEBOARD_DB`, else the
  user data folder); a missing file is never created. Exit status 1: the fetch failed, nothing changed; 3: fetched,
  but the decks were not updated (the app applies it itself).
- Legality data fetched before Living Legend support no longer loads: fetch again.
- **CI doesn't fetch the card data:** fabtcg.com answers GitHub runners with 403, so the real-data tests run only
  locally (owner decision). CI excludes `local_only` tests and uses fixtures for the fetch, parsers and rules.
  CI and the local full suite require any selected test that needs missing data to fail. Real-data tests check
  invariants, never exact counts. The fixtures `tests/fixtures/cards_sample.csv` (real English rows) and
  `tests/fixtures/legality_sample.json` (hand-made lists, in `dump_legality_data`'s exact layout) are `-text`.

**Products cache:** `data/cards/products.json` is only an input to the next fetch, which then reads the list newest
change first and merges; anything doubtful makes it download the whole list (about 68 pages, one request per second).
Assumption and accepted risk (owner): the vault moves a product's `updated_at` whenever its `release_date` or
`product_name` changes. This can't be proven from outside; a date changed without it stays stale until something else
triggers a full download (or `--full-products`). There is no periodic full download and no re-check of unreleased
products. A product already released keeps its date when a newer list gives none or a later one.

The page `https://fabtcg.com/coming-soon/` is not used: it lists only a few upcoming products under marketing names
that are not the vault's `product_name`s. The products API ignores `search`, `product_name` and `page_size`.

## The vault's CSV

One row per **printing per language**; only English rows are read, grouped by `card_id` into one card per name +
pitch. Game fields must agree across a card's English printings (non-English rows can disagree). Facts about the data
that the code relies on:

- **Types come from the printed type line**, not the vault's type columns (`face_1_talents`, `_classes`, `_types`,
  `_subtypes`): those miss or contradict the line on some cards, and the talent column also holds hero monikers and
  set names.
- Type lines use `-`, an en dash (some tokens), `/` (hybrids) and `||` (split halves) as separators; trailing spaces
  occur. Some type lines name a hero (`Scurv Companion - Off-Hand Ally`, `Arakni Mentor`).
- The textbox marks keywords in `**bold**`, with quirks: spaces inside the markers (`**Blood Debt **`), an empty pair
  (`****`), a bold run starting with a space. It mostly lacks reminder text `_( ... )_`, but a few cards keep some.
- Pitch `4` is purple (only `Soul of Existence`). Cost, power and defense may be variable (`X`, `XX`, `*`).
- A `card_id` with `--` holds two faces: split cards (name and type line hold both halves) or double-faced cards
  (`face_2_*` is the back face, the vault naming the front). One back face can serve several fronts. A few cards
  repeat the front in the back face's `true_*` fields (`Min, Genius`), so no `Min, Mad` card exists. On other card
  ids a second face is a back-to-back printing (young heroes, tokens) and is ignored.
- The same name + pitch can have two card ids (`Olé` blue); they are one card. A name can exist pitched and
  pitchless (`Hyper Driver`: Action Items and a token).
- Placeholder entries (`Placeholder Weapon`) have real type lines; only their name marks them (owner decision: never
  counted or offered).
- Some Necromancer equipment is also Action or Instant: deck cards, like Mechanologist Evo cards (owner decision).
  `Legendary` is a keyword, not a rarity.
- Keyword rules and the reviewed vocabularies are in `cards/keywords.py`. Reminder text is not the card's own text
  (owner decision). How a card has a keyword (unconditional, conditional, only mentioned) comes from the sentence
  around it; a mention in a clause no reviewed phrase decides is listed after a fetch.
- Tokens are the entries with `Token` in the type line. Which tokens a card's text makes (create, equip, counts as,
  transform into) and which it otherwise mentions is read from its sentences (`cards/tokens.py`); the phrasings found
  are checked by a slow test against the card data, so a new phrasing fails it after a fetch.

- `Card.text` is the textbox as plain text (`cards/text.py`): no reminder text or bold marks, one line per paragraph.
  The card roles (`domain/card_roles.py`) match phrases in it. A slow test fails when a phrase is on no card any more,
  so a fetch with new wording can need a review of that table. Two card ids of one card may differ in wording: the
  first one's is kept.

Names are looked up exactly, else loosely (case, accents, quotes, hyphens, spaces) when exactly one card matches
(owner decision).

## Legality

The rules are in the docstring of `cards/legality.py`; the pages read are in `cards/policy.py`. Owner decisions behind
them:

- Super Rare is its own rarity: such a card is Silver Age legal only when reprinted at rare or lower.
- Benched heroes are Silver Age "legal and banned" (the page calls them "not legal"), so their decks still read as
  SAGE. A benched name benches that card only (`Oscilio` does not bench `Oscilio, Scion of the Third Age`).
- Page dates (bench From/Until, Living Legend effective dates) are not read: a status changes when the page changes
  and the data is fetched again.
- Where the vault and the policy page disagree, the page wins.
- Pit-Fighter, Adjudicator and Merchant heroes and the Cosplay Pack Necromancer promos are legal nowhere although no
  page says so; the promos are listed by name, so a reprint stays excluded until the list in code is edited.
- A product the card data names but the products list doesn't is stored without a date and reported by the fetch
  ("unknown date + notice"); a slow test fails while a card is only in such products. A card without any date counts
  as unreleased. Unreleased cards are legal; deck checks warn about them.

Release dates leave out pre-release products unless the card is in nothing else; judge, marketing and Pro Tour promos
count. A typo on a policy page is fixed in `PAGE_NAME_ALIASES` (`cards/legality.py`). `legality.json` is covered by
the version's hash, so a hand edit fails the load.

## Legality overrides

When the policy pages lag or are wrong, `data/legality_overrides.toml` (beside `data/cards/`) corrects the built
legality. You write it by hand; it is local only (gitignored). TOML, UTF-8, one `[[card]]` table per entry:

```toml
[[card]]
name = "Ball Lightning"   # required; matched like the policy page names
pitch = "red"             # optional: red | yellow | blue | purple; omitted = every pitch of that name
cc = "legal"              # optional: "legal" | "banned" | "not legal"
sage = "banned"           # optional, same values
ll = "legal"              # optional, same values (Living Legend format)
ll_restricted = false     # optional: true | false (on the Living Legend restricted list)
living_legend = true      # optional: true | false
```

- An entry sets at least one of the last five; a field left out keeps what the rules decided. Unknown keys fail, and
  two entries that set the same field of the same card must agree.
- Overrides win over every rule. `banned` means legal but banned. Pitchless cards are named without `pitch`.
- No cascade: an entry changes only the cards it names. `living_legend` changes only the mark, not `cc`: to retire a
  hero write `cc = "not legal"` and `living_legend = true`, and give each signature weapon its own entry. It fails on
  a card that is not a hero.
- Bench a hero with `sage = "banned"`, unbench with `sage = "legal"`. Only front faces can be named.
- The app reads the file when it loads card data (edit, then restart). The fetch reads it before downloading: a
  malformed file, or one that doesn't fit the new data, fails the fetch and keeps the data on disk.
- It is not part of the version, so an edit makes no card update summary. If an entry doesn't fit an earlier version,
  that version can't be loaded for a summary.

## Unreviewed terms

A new bold term, type word or rarity never stops the data from loading or fails a test (owner decision). Until
reviewed it gets an optimistic default: a bold term is a keyword, a type word gives a `type:` tag. A new rarity is the
exception: not Silver Age legal until reviewed. The fetch prints the list and writes it to
`data/cards/unreviewed_terms.txt`; the slow tests warn with it. To review, add a bold term to `KEYWORDS` or
`NON_KEYWORDS` (`cards/keywords.py`), a type word to `TYPE_TAG_WORDS` or `DROPPED_TYPE_WORDS` (`engine/tags.py`), a
rarity to `KNOWN_RARITIES` (and `SAGE_RARITIES` if it counts; `cards/legality.py`), and commit. A multi-word type
phrase (`MULTI_WORD_TYPES`) shows up as its single words.

## Hero art

The deck banner and the matchups show each hero's face. The art comes from the vault's CSV: every printing links
the whole card image (`face_1_thumbnail_large`, 546 x 763, on LSS's image host). The art is Legend Story Studios'
and its artists' (owner decision: it is used the way fan sites routinely use hero art, with the credit "Hero art ©
Legend Story Studios and its artists" in the About dialog; LSS publishes no fan content or image policy). It is
downloaded to the user's own machine and never committed or redistributed.

- **Fetch.** After the card data and the decks' update, `fetch/hero_art.py` downloads one image per hero
  (the plain printing's, else the first's) it does not have yet, cuts the art box out (left 62, top 114, 422 x 314 of 546, scaled by the width) and
  saves it as `data/cards/hero_art/<slug>-<hash>.webp`, shared by all card data versions. Delete a file to fetch it
  again. The client follows no redirects, takes only the vault's image host, caps the size and refuses an image that
  is not a card's size. A hero that fails (no link, offline, wrong image) is listed after the fetch; the art is
  decoration, so it never fails the fetch, and Back faces never get art. When the host does not answer three times in
  a row, the rest waits for the next fetch.
- **Where the face is.** The art is cropped by the face's focal point (fractions of the art box): the default is
  `(0.5, 0.22)` and `HERO_FOCUS` in `domain/hero_focus.py` holds the exceptions. `uv run python
  scripts/hero_focus_review.py` writes a local page of every hero's art: click a face to move its marker (the round
  preview is what the app draws), "Copy table" copies the entries that differ from the default into `HERO_FOCUS`. The
  fetch lists the heroes that have no entry yet, so a new hero gets a look. There is no face detection: LSS's art is
  painted and varied, and a person checks it in minutes.
- **Serving.** `GET /api/heroes/art` lists the heroes that have art with their focal point and `GET
  /api/heroes/art/{hero}` serves one (404 without art; the name is looked up in the card data, never joined to a
  path). A hero without art keeps its initials circle (owner decision, instead of a neutral placeholder).
- **Not in the printed PDF** (out of scope of the issue).
