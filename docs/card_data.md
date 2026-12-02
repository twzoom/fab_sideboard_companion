# Card data

The card database is Legend Story Studios' official [card vault](https://cardvault.fabtcg.com) card data
CSV ("Download Card Data": `https://d1pn9y8e99aays.cloudfront.net/public_card_data.csv`), switched from the
community flesh-and-blood-cards set by owner decision (2026-11-15). **Legality, bans and release dates**
are built at the same time from LSS's card legality policy pages and the vault's products list (see
"Legality: LSS's policy pages" below). Card data is never edited by hand; legality is corrected in a local
override file (see "Legality overrides" below).

## Fetching

```sh
uv run python scripts/fetch_cards.py   # --db PATH (another deck library), --no-apply (only download),
                                       # --full-products (the whole products list, ignoring the cache)
```

One run downloads (all of it untrusted data that is only parsed, never executed):

- the CSV (about 34 MB) with a plain client User-Agent;
- the card legality policy and special use promos pages on fabtcg.com with a browser User-Agent (fabtcg.com
  answers 403 to plain clients; owner decision 2026-11-15);
- the vault's products list (see "Products cache" below), one request per second, with a plain client User-Agent:
  the whole list is about 68 JSON pages, an update with a cache usually one or a few.

Timeouts, connection errors, 429 and 5xx answers are retried three times with a doubling backoff; anything
else fails the fetch (`FetchError`, exit status 1). The script parses the pages and the products list into
`LegalityData` and loads everything as a card database; only then does it write:

- `data/cards/<version>/public_card_data.csv`, the file as downloaded;
- `data/cards/<version>/legality.json`, the parsed lists and release dates (never the HTML);
- `data/cards/<version>/SHA256SUMS`, `<sha256>  <file>` for both files (`sha256sum` format, `DATA_FILES`
  order);
- `data/cards/VERSION`, the version in use;
- `data/cards/products.json`, the products cache (below);
- `data/cards/unreviewed_terms.txt`, the unreviewed terms (below); gitignored, replaced by each fetch.

**Products cache** (#97): `data/cards/products.json` (gitignored, as is its temporary file `products.json.tmp`)
holds the whole products list (`cards.products.ProductCache`: per product `id`, `updated_at`, `product_name`,
`printed_language`, `release_date`). It is only an input to the next fetch: in no version folder, not in
`SHA256SUMS`, never read by `CardDatabase.load`. It is written after everything else succeeded, also when the card
data keeps its version, so a failed fetch leaves the old cache; if writing it fails, a notice is printed and the
fetch still succeeds.

- With a cache, the script reads the list newest change first (`CHANGED_URL`, `?ordering=-updated_at`) up to the
  first page holding a product changed more than a day (`CACHE_OVERLAP`) before the cache's newest `updated_at`
  (or the last page) and merges what it read into the cache by `id`. The release dates are built from the merged
  list as from a full one.
- **Full download** instead (a `fetch_cards: notice:` line says why): no cache, or an unreadable, invalid or empty
  one; pages not ordered by `updated_at`; more than `MAX_PRODUCT_PAGES` pages; a `next` link off the list or
  repeated; an HTTP answer that isn't retried (e.g. the API refusing `ordering`); two release dates for one product
  in the merged list; a merged total other than the stated count (a deleted or missed product). `--full-products`
  forces it (no notice; the app's button never passes it). A malformed page fails the fetch in either mode, as do
  timeouts, 429 and 5xx answers after the retries.
- **Assumption and accepted risk** (owner): the vault moves a product's `updated_at` whenever its `release_date` or
  `product_name` changes (not provable from outside; the count check catches additions the ordering missed). A date
  changed without it may stay stale until something else triggers a full download. There is no periodic full
  download and no re-check of unreleased products.
- **Released dates stay:** a product the version in use (`legality.json`) dates on or before today keeps that date
  when the new list gives it none or one after today, with a notice naming it; if the list no longer names it, it is
  also left out of `unlisted_products`. Without a readable earlier `legality.json` there is nothing to keep.
- **Why not the coming-soon page:** `https://fabtcg.com/coming-soon/` (probed 2026-11-29) lists only the next few
  products, under marketing names that are not the vault's `product_name`s, and nothing released, so it is not used.
  The API ignores `search`, `product_name` and `page_size`, so products can't be asked for by name.

**Version:** `vault-YYYY-MM-DD-<first 8 hex of the SHA-256 of SHA256SUMS>` (local download date, content of
both files, so a new ban alone makes a new version). The URLs always serve the latest data, so nothing is
pinned or committed (`data/cards/*/` and `data/cards/VERSION` are gitignored); data identical to a version
already on disk keeps that version, and older version folders are kept. `CardDatabase.load(version)` checks
both files against `SHA256SUMS` and `SHA256SUMS` against the version's hash part (`CardDataError` on a
truncated or edited file, or on a folder fetched before the legality build, which has no `legality.json`: fetch again);
`CardDatabase.from_path` (test fixtures) does not. `installed_version()` reads `VERSION`. **CI doesn't fetch
the card data:** fabtcg.com answers GitHub runners with 403, so the real-data tests run only locally (owner
decision 2026-11-17); in CI they skip (`tests/factories.no_card_data`) and the fetch, parsers and rules are
covered by the hand-made fixtures. Locally, `FAB_REQUIRE_CARD_DATA=1` makes the real-data tests fail instead of
skipping when the data is missing (use it for the full-suite run before a task's final commit). There is no
degraded mode (owner decision 2026-11-15): when a page can't be fetched or read, or a name on it matches no
card, the fetch fails and the data already on disk is kept and still loads.
Slow tests on the real data check invariants, never exact counts. A new LSS release that brings an unreviewed
type word, bold term or rarity only makes them warn (see "Unreviewed terms" below). Tests use the fixtures
`tests/fixtures/cards_sample.csv` (real English rows of about 70 cards) and
`tests/fixtures/legality_sample.json` (hand-made lists for those cards, in `dump_legality_data`'s exact
layout); both are `-text`.

**Applying to the decks:** after a successful fetch the script moves every deck of the deck library to the new
version at once, with no review (`changes.card_update.apply_card_data`, owner decision on #80), and prints the
summary: new heroes, legality changes per format, Living Legends, gone cards, newly flagged decks. The library is
`--db PATH`, else the app's (`FAB_SIDEBOARD_DB`, else the user data folder); a missing file is never created, and an
older schema is upgraded first. `--no-apply` skips this step. Exit status 0; 1 when the fetch failed (the data on
disk and the decks are unchanged); 3 when the data was fetched but the decks were not updated (the app applies it at
its next start). "The decks are already on <version>." means nothing was left to move, also when an open app applied
it first; the reverse race can give "database is locked", which the app's next run or start retries. A card that
is missing from the new data, or renamed in it, is left out of its decks and shows as an Error there; it returns if
later data has it again. Keep the older version folders: the summary compares against them (without them it lists no
card changes and counts every current flag of those decks as new).

**In the app:** it applies the installed version to every deck at each start (and when the version changes while it
runs), and the sidebar's "Update card data" button runs this script with the app's own library (`--db`), giving up
after 15 minutes. After exit status 3 the app applies the data itself right away.

## Shape

One row per **printing per language** (en, fr, ja, it, de, es, ...; about 49k rows, 18k English, 5.4k
cards on 2026-11-15). The header has 56 columns and must be exactly `cards.schema.COLUMNS` (a format change
fails loudly). Only English rows are read; `card_id` groups them into one card per name + pitch, and the
game fields (`face_1_true_*`, the type columns, and `face_2_*` on a double-faced card) must agree across a
card's English printings, or the load fails naming the card. Non-English rows can disagree (Heaven's Claws)
and are ignored. Per printing the card keeps `rarity`, `set_code` and `product_name` (`RawCard.rarities`,
`set_codes`, `product_names`; legality and release dates use them). Every value is a string.

## Fields used

| Column                    | Use                                                                                       |
|---------------------------|-------------------------------------------------------------------------------------------|
| `card_id`                 | Groups printings; the legality rules decide per card id. `--` joins two faces (see below). |
| `face_1_true_name`        | Card name; split cards use `||` (`Comet Storm||Shock`), written `Comet Storm // Shock`.   |
| `face_1_true_pitch`       | `""` (no pitch: `Pitch.WHITE`), `1`-`3`, or `4` (purple: only `Soul of Existence`).        |
| `face_1_true_cost/power/defense` | A number, `""`, or variable (`X`, `XX`, `XXX`, `X1`, `X3`, `*`): only numbers map, the rest is `None`. |
| `face_1_true_typebox`     | The printed type line: **types** come from it (see below).                                |
| `face_1_true_textbox`     | Card text; keywords are its `**bold**` terms outside reminder text (see below).           |
| `face_2_*`                | The back face of a double-faced card.                                                     |

Not used: `face_1_true_pitch_chi` (Chi resources), `face_1_true_color`, `life`/`intellect` (heroes),
`traitbox` (`Agent of Chaos`), rules and flavor text, art, finishes.

### Types

`Card.types` holds every word of the type line as a slug, classes and talents included, as before. The
vault's own type columns (`face_1_talents`, `_classes`, `_types`, `_subtypes`, `;` lists) are **not** used for
it: they disagree with the type line on 14 cards (2026-11-15): empty on `Hide Tanner`, `Savage Sash`, `Run
Roughshod`, `Strength Rules All`; `Aetherize` says Action but is a Wizard Instant, `Cindering Foresight` the
other way round; `Attack` missing on `Arknight Ascendancy`, `Dread Triptych`; `(1H)` missing on `Graphene
Chelicera`; `Disease` missing on the three Disease tokens; `Treasure Island` has "Omens of the Third Age"
where its type line says "High Seas". The talent column also holds hero monikers (`Puffin`, `Scurv`, `Arakni`)
and set names (`Omens of the Third Age`, `Outbreak`, `Rosetta`). A slow test checks the class and talent
columns hold no unknown class or talent (`CLASSES`, `TALENTS` in `domain/cards.py`).

Type line rules (`cards.mapping.type_words`): separators `-`, an en dash (three Disease tokens), `/`
(hybrids) and `||` (split halves) are dropped; `(1H)`/`(2H)` lose the parentheses (`1h`, `2h`: hand use);
`MULTI_WORD_TYPES` keeps `Attack Reaction`, `Defense Reaction`, `Omens of the Third Age` and `High Seas` as one
word each. Trailing spaces occur (`Shadow Runeblade Hero - Demon `).

- **Hybrid cards** (`Guardian / Warrior Action`): `map_hybrid` reads the two sides from the ` / ` in the type
  line (`Card.hybrid_supertypes`). Split cards (`||`) are not hybrid.
- **Hero-named types:** `Sticky Fingers` (`Scurv Companion - Off-Hand Ally`), `Polly Cranka` (`Puffin`) and
  `The Hand that Pulls the Strings` (`Arakni Mentor`) name a hero; `map_named_heroes` matches runs of type
  words (not crossing a separator or `||`) against `hero_monikers` (each hero's name before the first comma,
  plus every moniker a Specialization names) into `Card.named_heroes`.
- **New type words** in the vault data (2026-11-15, Outbreak): `disease`, `zombie` (subtypes), `shears` (a
  weapon kind: `Morbid Shears`, placeholder icon added) and `outbreak` (a set name) give no type tag, like
  their kinds before; `placeholder-card` is gone (`Dragons of Legend` has an empty type line now).

### Keywords

`Card.keywords` (owner decision 2026-11-15) is every `**bold**` term of the text that is a known keyword,
also a keyword the card gives to other cards (`target attack gets **go again**`); see `cards/keywords.py`:

- `KEYWORDS`: the vocabulary, seeded from the community v8.2.0 `card_keywords` plus keyword-like bold terms
  of the vault data (added: `binds`, `cure`, `decay`, `incarnate`, `return-to-the-brood`, `shadow-resist`,
  `traverse`, `unfreeze`, `unique`, `usurp`, `veil`). `NUMBERED_KEYWORDS` take a number or `X` and keep it
  (`ward-10`, `arcane-barrier-x`); bare references (`auras with **ward**`) are the plain keyword.
- Patterns: `<moniker> Specialization` (`dromai-or-fai-specialization`) and `Essence of <supertypes>`
  (commas dropped: `essence-of-earth-ice-and-lightning`; `Card.essence` is what it grants).
- Compounds split: `Legendary <keyword>` (`Legendary Viserai Specialization`); `Legend of the Watery Grave`
  gives `legendary` + `watery-grave` (`COMPOUND_KEYWORDS`, as the community data read it).
- `NON_KEYWORDS` (reviewed, not keywords): ability labels (`Action`, `Instant`, `Attack Reaction`, `Defense
  Reaction`, `Once/Twice/Thrice per Turn ...`, the typo `One per Turn Action`), the `Attack` effect,
  inflected forms (`boosted`, `fused`, `marked`, `wagers`, ...: a reference, not the keyword), `specialization`
  alone and `mentor` (a card type).
- Reminder text `_( ... )_` is not the card's own text (PM decision 2026-11-15): it is removed before the bold
  terms are read. `true_textbox` mostly lacks it, but a few cards keep some (`Hala Specialization _(You may
  only have this ...)_`, `**spellvoid 2**. _(If you would ...)_`).
- Markup quirks: spaces inside the markers (`**Blood Debt **`), an empty pair (`****`), a bold run starting
  with a space (`.** Go again**`). Terms are slugged after trimming.

A bold term in neither list is unreviewed (see "Unreviewed terms"). Compared with community v8.2.0
the keyword sets differ on about 590 cards, mostly granted keywords (`go again` on 282 cards).

### Card kinds

Unchanged from the community data (`Card` properties in `domain/cards.py`): hero, Demi-Hero, token, equipment
zones, off-hand, quiver, weapons (`1H`/`2H`), perched companions (`Perched` keyword + a hand use: loadout
equipment), zone-less Modular equipment, and **deck equipment** (equipment that is also Action or Instant).
Deck equipment now includes five Necromancer cards (`Adaptive Cadaver`, an Instant with no zone, `Death's
Door Knocker`, `Hemlock Heels`, `Skull Candy`, `Sugar Casket`), not only Mechanologist Evo cards (owner: they
are deck cards). `Legendary` is a keyword, not a rarity.

- **Weapon + Equipment:** `Parry Blade` (`Warrior Weapon Equipment - Sword (1H)`: a 1H weapon that is also
  equipment) and `Nitro Mechanoid` (a back face: `Weapon`, `Equipment`, `Item`, no hand subtype).
- **No zone:** `Nitro Mechanoid` and the Demi-Hero `Teklovossen, the Mechropotent` (both back faces), the
  Modular `Adaptive ...` equipment, and `Adaptive Cadaver`.
- **Same name, pitched and pitchless:** `Hyper Driver` is red/yellow/blue Action Items and a pitchless token;
  name + pitch keeps them apart (a "white or red" PDF line resolves to the red card).
- **Non-deck entries** (`Card.is_non_deck`: never counted, never offered, not loadout equipment or weapons):
  Macros, Events (incl. event equipment such as `Bloodied Shield`, `Tourney Flip Visor`), entries with an empty
  type line (`Marked`, `Dragons of Legend`) and the vault's **placeholders** `Placeholder Weapon` (set BDD,
  `Guardian Weapon - Hammer (1H)`) and `Placeholder Equipment` (set XXX). Placeholders have a real type line,
  so mapping marks every card named `Placeholder ...` with the type word `placeholder-card` (owner decision
  2026-11-15); a slow test fails on any placeholder-looking entry (by id, name, type line or text) not named
  that way.

### Double-faced cards and back faces

A `card_id` with `--` holds two faces (59 on 2026-11-15):

- **Split cards** (11, `comet-storm--shock-1`): no second face; the name and type line hold both halves.
- **Double-faced cards** (48): `face_2_*` is the back face. The vault names the front, so the community
  mutual-front override (`Levia, Redeemed` / `Blasmophet, Levia Consumed`) is gone: Levia is the front.
  The front `Card` gets the back's types (`back_face_types`); `Singularity` flips into the Demi-Hero
  `Teklovossen, the Mechropotent` (`flips_to_demi_hero`). Each distinct back face (name + pitch) is one
  `Card` with `is_back_face` (never counted or sideboarded): `Inner Chi` backs 12 Mystic cards, `Viserai,
  Usurper` two Viserai heroes; faces sharing a key must be identical. A back face takes its fronts' legality
  (`legality.combine`: per format the most permissive status of its fronts). A back face that is also a card of
  its own (`Fyendal's Spring Tunic`, `Blossom of Spring`, ...) is that card, not a back face.
- **Data quirk:** `min-genius--min-mad` and `min-half-genius--min-half-mad` repeat the front in the back
  face's `true_*` fields (`face_2_name` is `Min, Mad`, `face_2_true_name` `Min, Genius`), so no `Min, Mad`
  card exists; by the rule above the "back face" is the front itself.
- On other card ids a second face is a back-to-back printing (young heroes, tokens, 75 ids) and is ignored.

Changes against community v8.2.0: `Inner Chi` is now only a back face, and pitchless (the community listed a
blue `Inner Chi` of its own; a text line `Inner Chi (blue)` now fails on the pitch instead of being dropped as
a back face), as is `Bank Breaker` (the back of `Construct Bank Breaker`, a 2H weapon:
no longer a decklist card). `Intellect Penalty` (a Macro) and the spelling `Ez Sqeez Bookie Syndicate` are
gone (`Ezy Sqeez Bookie Syndicate`); `Knife Through Butter` is `Knife through Butter`, `Gate to íArathael`
is `Gate to i'Arathael` (owner: no stored-data migration).

### Duplicates

The vault lists `Olé` (blue) under two card ids (`ol-3`, `ole-3`); cards sharing a name + pitch merge when they
map to the same `Card` (legality included) and fail loudly otherwise.

## Name lookup

`CardDatabase.by_name(name)` (owner decision 2026-11-15) tries the exact name, then a loose match
(`loose_name`: case, accents, quotes and apostrophes, hyphens and dashes, repeated spaces) accepted only when
exactly one card name matches; otherwise `UnknownCardError` with suggestions (all loose matches when several
match). `find(key)` does the same for a `CardKey`; `get(key)` is exact. The Fabrary importers use them, so
`Ole`, `ole` and `Olé` all import as `Olé`.

## Legality: LSS's policy pages

Legality, bans, Living Legend marks and release dates are built at setup by `scripts/fetch_cards.py` (owner
decisions 2026-11-15) from three sources; the committed vault snapshot and its hash are gone.

**Sources** (parsed as data only; the HTML is never saved):

- `cards/policy.py`: the card legality policy page (`POLICY_URL`). Under the `<h1>` **Classic Constructed**:
  the "Living Legend Heroes" table (columns Hero, Signature Weapon; a `<br>` separates two weapons, `–` means
  none) and the list under the **Banned** heading. Under **Silver Age**: the "Benched heroes" table (Hero,
  From, Until; only the hero is read) and the **Banned** list. Under **Living Legend** (read 2026-11-27): the
  **Banned** and **Restricted** lists; both headings are required. Under a Banned or Restricted heading (up to
  the next heading) there must be exactly one flat list, or none and "There are no banned (restricted) cards"; a
  second list, a table or a nested list fails (`PolicyPageError`), as does a nested promos list. The other
  formats (Blitz, UPF) and the history of benched heroes are not read.
- `cards/policy.py`: the special use promos page (`PROMOS_URL`): the list after the paragraph "The following
  special use promos are not legal ...".
- `cards/products.py`: the vault's products list (`PRODUCTS_URL`, JSON, ten per page, each page naming the
  `next`; each product needs `id` and a timezone-aware `updated_at`): `product_name` and `release_date`, all
  print languages (the CSV's English printings name a few non-English products). Only the products the CSV's English printings name are kept (`release_dates(products,
  wanted)`), so a new unrelated product doesn't change `legality.json` or the version. A kept name the list
  gives no date for, or doesn't list at all, is stored as `null`; the ones it doesn't list at all are also
  recorded in `unlisted_products` and printed by the fetch as a notice (owner decision 2026-11-17: "unknown date +
  notice"; a slow real-data test fails while any card is only in such products, so a local run shows it). A
  kept name with two different dates fails.

**`legality.json`** (`cards.legality.LegalityData`, strict pydantic, written by `dump_legality_data`):

```json
{
 "policy": {
  "special_use_promos": ["Fabric of Spring", ...],
  "living_legends": [{"hero": "Dash, Inventor Extraordinaire", "weapons": ["Teklo Plasma Pistol"]}, ...],
  "cc_banned": [{"name": "Ball Lightning", "pitch": null}, {"name": "Bonds of Ancestry", "pitch": 3}, ...],
  "benched": ["Chane", "Briar", ...],
  "sage_banned": [{"name": "Aether Flare", "pitch": null}, ...],
  "ll_banned": [{"name": "Crown of Seeds", "pitch": null}, ...],
  "ll_restricted": [{"name": "Crippling Crush", "pitch": null}, ...]
 },
 "release_dates": {"Arcane Rising": "2020-03-27", "Some Product": null, ...},
 "unlisted_products": []
}
```

Names are kept as the pages spell them (curly apostrophes, typos); `SHA256SUMS` covers the file, so a hand edit
fails the load.

Both Living Legend lists are required (an empty list is fine). Card data fetched before Living Legend support
lacks them and no longer loads: the `LegalityError` says so and names `scripts/fetch_cards.py`; fetch it again.
Such an earlier version can't be loaded for a card update summary either, so that summary shows no card changes.

**Rules** (`cards.legality.decide`, per vault `card_id`; page last checked 2026-11-17):

- **Classic Constructed:** every card except young heroes (a hero with the `Young` subtype), the heroes of the
  Living Legend table and their signature weapons, and special use promos. Cards on the CC ban list are legal
  and banned (bans are flagged, not hidden).
- **Silver Age:** cards with an English printing at a `SAGE_RARITIES` rarity (`common`, `rare`, `basic`,
  `token`); `promo`, `marvel`, `promo-marvel`, `gold`, `gold-marvel`, `majestic`, `super-rare`, `legendary`
  and `fabled` don't count. Super Rare is its own rarity: a Super Rare card is SAGE legal only when reprinted at
  rare or lower (owner). Heroes need the `Young` subtype. Special use promos are not legal. Cards on the SAGE ban
  list and the heroes of the Benched table are legal and banned (the page calls benched heroes "not legal";
  they stay "banned" as in the vault snapshot, so a benched hero's deck still reads as SAGE; `benched` stays
  its own list in `legality.json`).
- **Living Legend (format):** every card, including Living Legend heroes and their signature weapons, except
  young heroes and special use promos; rarity doesn't matter (policy page, read 2026-11-27). Cards on the Living
  Legend ban list are legal and banned. Cards on its restricted list get `Card.restricted[Format.LL]` (deck and
  matchup checks allow one copy per name, `formats.validate.restricted_flags`). The card update summary does not list
  restricted changes.
- **Never legal (code, #94):** heroes whose type line has a `NOT_LEGAL_HERO_TYPES` word (`pit-fighter`,
  `adjudicator`, `merchant`; heroes only) and the cards of `NOT_LEGAL_CARDS` (Cosplay Pack promos, at their
  pitch) are not legal in CC, SAGE and LL. Applied after the page rules (a page ban doesn't make them "banned"),
  to every card data version on load; `legality.json` is unchanged. The list is by name, so a reprint stays
  excluded until the list in code is edited (owner 2026-11-28). A listed name the card data lacks is skipped;
  one without its pitch fails. Overrides still win.
- **Ban and restricted entries:** `Name` covers every pitch, `Name (Red)` one pitch (`BanEntry.pitch`);
  `Name (Yellow, Blue)` is read as one entry per color. With any other word in the parentheses the whole text is
  the name, which matches no card and fails the fetch.
- **Living Legends:** the table's heroes get `Card.living_legend` (heroes only; a weapon is just not CC legal).
- **Benched entries** are young heroes' names (`Chane`), matched like every name (a name matching several
  cards loosely fails); only when it matches no card name, the one young hero whose moniker (the name before
  the first comma) it is. Only that card is benched: `Oscilio` does not bench the young `Oscilio, Scion of the
  Third Age` (owner decision 2026-11-17). Benched heroes stay SAGE "legal + banned" (owner decision
  2026-11-17).
- **Page dates are not read** (owner decision 2026-11-17): the bench table's From/Until and the Living Legend
  "not legal from the Friday of that week" apply as soon as the page lists them; a status changes when the page
  changes and the data is fetched again.
- **Pooling:** the vault lists `Olé` (blue) under two ids; card ids with the same name + pitch pool their
  rarities and products, so they get one status.
- **Back faces** take their fronts' status (`legality.combine`, the most permissive per format).
- `KNOWN_RARITIES` lists every reviewed rarity; a rarity outside it is not SAGE legal until the owner reviews it
  (see "Unreviewed terms").

**Matching names:** a name on the pages matches a card name exactly, else loosely (`cards.names.loose_name`:
case, accents, quotes, hyphens) when exactly one card name matches. `PAGE_NAME_ALIASES` fixes page typos:

| Page spelling            | Card                      |
|--------------------------|---------------------------|
| `Briar, Warden of Thorn` | `Briar, Warden of Thorns` |
| `Squizzy and Floof`      | `Squizzy & Floof`         |

**Release dates** (`legality.release_date`): `Card.release_date` is the earliest date of the dated products
its English printings come from, leaving out pre-release products (`Pre-release - Rosetta`,
`PRE_RELEASE_PREFIX`) unless the card is only in pre-release products, which then give the date (none on
2026-11-17). Judge, marketing, Pro Tour and other promo products count. A card none of whose products has a
date gets `None`: unreleased with the date unknown (owner decision 2026-11-17; the fetch never fails over a
missing date). Unreleased cards are legal (owner); `formats.validate.unreleased_flag` (in `validate_deck`,
which takes `today`) adds a `deck.cards_unreleased` Warning naming each unreleased card with its date, or
"(release date unknown)", until that date (the UI passes the system date, tests a fixed one;
`Card.released_by(today)` is False for `None`). #16 adds it to matchups.

**Failures** stop the fetch (exit status 1, nothing written, the data on disk is kept); the message names the
page and section:

- `PolicyPageError`: a heading, table or list is missing or empty, or a Banned or Restricted heading holds a
  second list, a table or a nested list, e.g. `card legality policy page: no
  'Silver Age' section (an <h1> heading)` or `card legality policy page, Classic Constructed, Living Legend
  Heroes: no table with the columns Hero, Signature Weapon`;
- `ProductsError` / `FetchError`: a malformed products page, a `next` link off the list, or a total that is
  not the stated count;
- `LegalityError`: a listed name that matches no card or several (`card legality policy page, Silver Age,
  Banned: 'Nope' matches no card (a typo on the page goes in cards.legality.PAGE_NAME_ALIASES)`), a
  Living Legend or benched entry that is not a hero, a `Name (Red)` without a red card, a product of the card
  data missing from `release_dates` (lists built for other card data; a `null` date is fine);
- `FetchError`: a 403 from fabtcg.com says the site refused the client (it blocks some networks, e.g. cloud or
  CI machines such as GitHub's runners); there is no fallback (owner).

**Against the 2026-11-11 vault snapshot** (report to the owner): the differences are cards released
since (Mastery Pack Assassin and Armory Deck Dr. Mortimer, 2026-11-14) or not yet released (Outbreak), which
the vault shows as not legal; Super Rare-only cards (SAGE); the vault's Living Legends and signature weapons
shown as CC "banned"; Cindra becoming a Living Legend; and non-deck entries (events, macros, marvel-only
tokens). Where the vault and the page disagree, the page wins and the vault's extra or missing entries are
not used (owner decision 2026-11-17): the vault's bans of Entwine Lightning, Orb-Weaver Spinneret (yellow,
blue) and Absorb in Aether, which appear nowhere on the page; the page's bans of Bonds of Ancestry (yellow),
Traverse the Universe and Volzar (SAGE), which the vault lacked. The Smash Palace Pit-Fighter heroes, the
Cosplay Pack Necromancer promos and The Librarian, Magister of History, which no list on the page names, are
not legal since #94 (the code exceptions above), together with the Merchant heroes (owner decision); the rest of
the "page wins" outcome stands.

## Legality overrides

When the policy pages lag or are wrong, `data/legality_overrides.toml` (beside `data/cards/`) corrects the
built legality. You write it by hand; it is local only (gitignored, no example file is committed). No file, an
empty file or one without a `[[card]]` table means no overrides. It is TOML (comments allowed), UTF-8 (a BOM is
fine), with one `[[card]]` table per entry:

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

- An entry sets at least one of `cc`, `sage`, `ll`, `ll_restricted` and `living_legend`; a field left out keeps what the rules
  decided. Unknown keys fail.
- **Overrides win** over every rule above, including the rarity, young/adult hero and promo rules and the
  never-legal code exceptions (#94). `banned` means legal but banned, as on the ban lists.
- **Pitch:** any entry may name one pitch (`purple` is pitch 4). Pitchless cards are named without `pitch`.
- **No cascade:** an entry changes only the cards it names. `ll_restricted` changes only the restricted mark. `living_legend` changes only the mark (the
  "(Living Legend)" reason and the card update summary), not `cc`: to retire a hero write `cc = "not legal"`
  and `living_legend = true`, and give each signature weapon an entry of its own. `living_legend = true` on a
  card that is not a hero fails.
- **Benched heroes** are SAGE "legal + banned", so bench a hero with `sage = "banned"` and unbench with
  `sage = "legal"`.
- **Names** match exactly, else loosely when exactly one card name matches. Only front faces can be named: back
  faces follow their front cards (`legality.combine`).
- **Redundant entries** are fine. Two entries that set the same field of the same card must agree.
- **Errors** (`cards.legality.OverrideError`): a file that can't be read or is malformed, a name that matches no
  card or several, a missing pitch, conflicting entries. The message names the file, and for entry problems the
  entry number (1-based) or, for a malformed file, what pydantic or the TOML parser reports.
- **When it applies:** the app reads it when it loads card data (edit, then restart; an app that has loaded the
  card data keeps it). `scripts/fetch_cards.py` reads it before downloading: a malformed file, or one that
  doesn't fit the new data, fails the fetch, writes nothing and keeps the data on disk. Fix or remove the entry
  and fetch again.
- It is **not part of the version** or `SHA256SUMS`, so an edit makes no card update summary. Earlier versions
  loaded for a summary get the same overrides, so the summary shows only data changes. If an entry doesn't fit
  an earlier version (it names a card the old data lacks), that version can't load: the summary then lists no
  card changes and counts every current flag of those decks as new.
- In code only the app and the fetch script load it (`cards.overrides.load_default_overrides()`);
  `CardDatabase` loaders and `legality.decide` apply the `overrides` they are given.

## Unreviewed terms (#32)

A new bold term, type word or rarity never stops the data from loading or fails a test (owner decision
2026-12-01). Until the owner reviews it, it gets an optimistic default: a bold term is a keyword (a `Legendary`
prefix still splits off), a type word gives a `type:` tag. A new rarity is the exception: it stays not SAGE
legal until reviewed. `cards/review.py` collects them with the cards they appear on; `fetch_cards.py` prints the list (five cards per term) after each fetch and writes
all cards to `data/cards/unreviewed_terms.txt`, removed when nothing is unreviewed. The slow tests warn with the
same list (`tests/factories.warn_unreviewed`). To review: add a bold term to `KEYWORDS` or `NON_KEYWORDS`, a type
word to `TYPE_TAG_WORDS` or `DROPPED_TYPE_WORDS` (`engine/tags.py`), a rarity to `KNOWN_RARITIES` (and
`SAGE_RARITIES` if it counts), and commit; other users get it with the next version. A multi-word type phrase
(`MULTI_WORD_TYPES`) shows up as its single words.
