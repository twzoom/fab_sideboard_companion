# Card data

The card database is Legend Story Studios' official [card vault](https://cardvault.fabtcg.com) card data
CSV ("Download Card Data": `https://d1pn9y8e99aays.cloudfront.net/public_card_data.csv`), switched from the
community flesh-and-blood-cards set by owner decision (2026-11-15, T31a). **Legality and bans** still come from
a pinned snapshot of the vault (see "Legality: the official card vault" below; T13a) until T31b builds them
from LSS's policy pages. Card data is never edited by hand; corrections go in a documented override file (T67).

## Fetching

```sh
uv run python scripts/fetch_cards.py
```

The script downloads the CSV (about 34 MB) with a plain client User-Agent, parses it (it is untrusted data
and is never executed) and loads it as a card database with the pinned legality snapshot; only then does it
write anything:

- `data/cards/<version>/public_card_data.csv`, the file as downloaded;
- `data/cards/<version>/SHA256SUMS`, `<sha256>  public_card_data.csv` (`sha256sum` format; T31b adds its
  parsed policy lists here);
- `data/cards/VERSION`, the version in use.

**Version:** `vault-YYYY-MM-DD-<first 8 hex of the CSV's SHA-256>` (local download date, content). The URL
always serves the latest data, so nothing is pinned or committed (`data/cards/*/` and `data/cards/VERSION` are
gitignored); data identical to a version already on disk keeps that version, and older version folders are
kept. `CardDatabase.load(version)` checks the CSV against `SHA256SUMS` and the version's hash part
(`CardDataError` on a truncated or edited file); `CardDatabase.from_path` (test fixtures) does not.
`installed_version()` reads `VERSION`. CI downloads the data on every run. **Until T31b, the fetch itself
fails** (a fresh setup and every CI run, not just the slow tests) when LSS adds a card the 2026-11-11 legality
snapshot lacks; the data already on disk is kept and still loads (owner decision 2026-11-15: no degraded mode).
Slow tests on the real data check invariants, never exact counts; a new LSS release that brings an unknown
type word or bold term turns them red on purpose (decide with the owner). Tests use the
fixture `tests/fixtures/cards_sample.csv` (real English rows of about 70 cards; `-text`).

## Shape

One row per **printing per language** (en, fr, ja, it, de, es, ...; about 49k rows, 18k English, 5.4k
cards on 2026-11-15). The header has 56 columns and must be exactly `cards.schema.COLUMNS` (a format change
fails loudly). Only English rows are read; `card_id` groups them into one card per name + pitch, and the
game fields (`face_1_true_*`, the type columns, and `face_2_*` on a double-faced card) must agree across a
card's English printings, or the load fails naming the card. Non-English rows can disagree (Heaven's Claws)
and are ignored. Per printing the card keeps `rarity`, `set_code` and `product_name` (`RawCard.rarities`,
`set_codes`, `product_names`; T31b uses them). Every value is a string.

## Fields used

| Column                    | Use                                                                                       |
|---------------------------|-------------------------------------------------------------------------------------------|
| `card_id`                 | Groups printings; joins the legality snapshot. `--` joins two faces (see below).          |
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

A slow test fails on any bold term in neither list (the owner decides). Compared with community v8.2.0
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
  (`combined_vault`: per format the most permissive status of its fronts). A back face that is also a card of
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

## Legality: the official card vault

The vault (`https://api.cardvault.fabtcg.com/carddb/api/v1/`) is LSS's own card database. A snapshot of
its per-format legality, fetched on 2026-11-11 by the former `scripts/fetch_legality.py` (removed in T31a: it
needed the community data), is committed at `data/cards/legality/vault-2026-11-11.json` (one card per line:
`card_id`, vault `name`, `pitch` with 0 for none, `cc`, `sage`, and `checked`/`living_legend` when true) and
pinned by `data/cards/legality.sha256` (`<sha256>  <path>`, `sha256sum` format; `.gitattributes` marks both
`-text`). `CardDatabase.load` checks the hash, so a hand-edited snapshot fails to load. Its
`community_version` field is history only (no longer checked). Tests use `tests/fixtures/legality_sample.json`
(the snapshot's entries for the fixture cards).

**Joining** is by `card_id`, exactly (`LegalityIndex`); the CSV and the snapshot share the ids (5,389 cards on
2026-11-15). A card missing from the snapshot fails the load (`LegalityError` naming it), and so does the fetch:
until T31b, a newer LSS release can't be loaded. Every card's `legality_source` is `VAULT`.

How the snapshot was built: `advanced-search/?language=en` lists every card; `legal_formats=Classic
Constructed` / `Silver Age` list the cards legal in a format; heroes missing from a legal list although of the
format's age had their card page `card_id/<id>/` read (`card_legality`: `legal`, `not legal`, `banned`,
`restricted`, plus the vault's Living Legend format); other cards missing from a legal list were `banned` when
the community data had them programmatically legal in that format, else `not legal`.

**Mapping** (`cards/mapping.py`): `legal` and `restricted` -> legal; `banned` -> legal and banned (the flag
says "banned"); `not legal` -> not legal. The vault does not tell a ban from a SAGE season sit-out (benched
heroes are `banned`) or from Living Legend (Dash is CC `banned`). `Card.living_legend` = hero and vault
`living_legend` and not CC legal (26 heroes on the snapshot); such cards are "not legal (Living Legend)" in CC
rather than banned.

**Differences from community v8.2.0** (2026-11-11 snapshot):

- CC, 41 cards: 15 newly banned (e.g. `Entwine Lightning`, `Searing Emberblade`, `Cintari Saber`), 4
  unbanned (`Brand with Cinderclaw` x3, `Bonds of Ancestry` yellow), 9 newly legal (e.g. `Hala Goldenhelm`,
  `The Librarian`), and 13 heroes no longer legal: 8 new Living Legends (Arakni Marionette, Dash I/O, Fai
  Rising Rebellion, Kassai of the Golden Sand, Kayo Armed and Dangerous, Oscilio Constella Intelligence,
  Verdance Thorn of the Rose, Victor Goldmane High and Mighty) plus `Brutus, Summa Rudis`, `Ruu'di, Gem
  Keeper`, `Taipanis, Dracai of Judgement`, `The Librarian, Magister of History` and `Theryon, Magister of
  Justice` (CC and Living Legend format both `not legal`).
- SAGE, 126 cards: 98 newly banned (incl. the benched `Chane`, `Briar`, `Oldhim`, `Oscilio`), 16 unbanned
  (incl. `Kano`, `Kayo`, `Ira, Crimson Haze`), 12 newly legal (incl. the heroes `Baalghor, Omen of the End`
  and `Prism, Advent of Thrones`).

## Open question 2: Silver Age legality

**Answer (T13a): legality and bans come from the official card vault snapshot**, which matches the
owner-verified SAGE hero list (the community data had Kano, Kayo and Ira banned and the benched Chane, Briar,
Oldhim and Oscilio legal). The vault does not tell a season sit-out from a ban. The override file (T67) layers
over the vault legality, for changes announced after the snapshot and, if needed, to mark sit-outs. T31b
replaces the snapshot with rules from LSS's policy pages.
