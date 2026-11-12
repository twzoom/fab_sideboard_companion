# Card data

The card database is the English `card.json` of the
[flesh-and-blood-cards](https://github.com/the-fab-cube/flesh-and-blood-cards) data set, pinned to one
release tag. Card data is never edited by hand; corrections go in a documented override file (T67).

## Fetching

```sh
uv run python scripts/fetch_cards.py
```

The script downloads `json/english/card.json` at the pinned tag into `data/cards/<version>/card.json`,
checks it against a pinned SHA-256, parses it as JSON (it is untrusted data and is never executed) and
writes the tag to `data/cards/VERSION`. Running it again keeps a file whose hash matches.

- **Pinned version:** `v8.2.0` (released 2026-06-30), the latest stable release. The `develop` branch is
  94 commits ahead (errata, Armory Deck AMO, promos) but untagged; pinning a release tag keeps the data
  reproducible. To move to a new release, change `VERSION` and `SHA256` in the script.
- **Not committed:** `card.json` is about 23 MB per version, so `data/cards/*/` is gitignored and fetched on
  setup. `data/cards/VERSION` is committed. Tests never read it: they use the small hand-picked fixture in
  `tests/fixtures/` (T5).

## Shape

`card.json` is a list of 4,862 objects, **one per card name and pitch** (no duplicates of name + pitch), so
one entry maps to one `CardKey`. Printings (sets, foils, art) are nested under `printings`. Every scalar
field is a **string**, including numbers; lists are lists of strings; legality fields are booleans.

## Fields used

### Identity

| Field   | Encoding                                                                                    |
|---------|---------------------------------------------------------------------------------------------|
| `name`  | Card name. Some names contain `//` (e.g. `Burn Up // Shock`); keep them as is.              |
| `pitch` | `"1"`, `"2"`, `"3"` or `""` (empty string) for no pitch. Never `null`, never missing.       |
| `color` | `"Red"`, `"Yellow"`, `"Blue"` or `""`. Redundant with `pitch`; do not use it.               |

- **No pitch** is the empty string `""` (892 cards: heroes, tokens, most equipment and weapons, and a few
  deck cards such as `Crouching Tiger`, `Fang Strike`, `Goldfin Harpoon`). Map it to `Pitch.WHITE`.
- **Pitch 4 (purple):** no card in v8.2.0 has pitch `"4"`; the only values are `""`, `"1"`, `"2"`, `"3"`.
  The fixture cannot include a real purple card; T5 should still accept `"4"` and reject anything else.
- **Same name, pitched and pitchless:** `Hyper Driver` has red/yellow/blue Action Item versions and a
  pitchless *Token* version. Name + pitch keeps them apart.
- **Oddity:** `Goldfin Harpoon` has `color: "Yellow"` but `pitch: ""`. Trust `pitch`.

### Cost, power, defense

`cost`, `power`, `defense` are strings: a number (`"0"`, `"3"`), `""` when the card has none, or a
variable value. Variable values seen in v8.2.0:

- cost: `"X"`, `"XX"`, `"XXX"`, `"X1"`, `"X3"` (e.g. `Germinate` `XX`, `Imposing Visage` `X3`)
- power: `"*"` (e.g. `Mutated Mass`, `Tough as a Rok`) and `"X"` (`Plasma Barrel Shot`)
- defense: `"*"` (e.g. `Arcanite Fortress`, `Headliner Helm`)

The domain model maps `""` and every non-numeric value to `None`. `health`, `intelligence` and `arcane` use
the same encoding (heroes have `health`/`intelligence`; `arcane` can be `"X"`); they are not used yet.

### Types, keywords, classes and talents

| Field           | Encoding                                                                                  |
|-----------------|-------------------------------------------------------------------------------------------|
| `types`         | List of every word of the type line: class, talent, card type and subtypes alike, e.g. `["Mechanologist", "Action", "Equipment", "Evo", "Chest"]`. Multi-word entries exist (`"Attack Reaction"`, `"Defense Reaction"`, `"Demi-Hero"`). |
| `type_text`     | The printed type line (`"Mechanologist Action - Construct"`, `"Warrior Weapon - Sword (1H)"`). Display only: it has typos (`Parry Blade` misspells its class). |
| `card_keywords` | Keywords printed on the card: `"Go again"`, `"Blade Break"`, `"Arcane Barrier 1"`, `"Ward 10"`, `"Legendary"`, `"Rhinar Specialization"`, ... Parameterized keywords keep their number. |
| `traits`        | Rare (`"Agent of Chaos"` on the Arakni Demi-Heroes); not used.                            |

There are no separate class/talent fields: classes and talents are the class and talent words in `types`
(`Generic`, `Warrior`, `Mechanologist`, ...; `Light`, `Shadow`, `Draconic`, `Elemental`, `Ice`, `Earth`,
`Lightning`, `Royal`, `Chaos`, `Revered`, `Reviled`, `Mystic`, ...). T6 needs a fixed list of class and
talent names to split them out: `CLASSES` and `TALENTS` in `cards/mapping.py`.

**Hybrid cards** (`"Guardian / Warrior Action"`, 82 names) list both sides in `types`; only `type_text` has the
` / ` that separates the two supertype sets, so `map_hybrid` reads the sides from it (`Card.hybrid_supertypes`).
Split cards use ` // ` (`Comet Storm // Shock`) and are not hybrid. **Essence** (`"Essence of Earth and
Lightning"`) on 19 heroes maps to `Card.essence`; `Bravo, Star of the Show` has it split at the commas
(`"Essence of Earth", "Ice", "and Lightning"`), which `map_essence` joins back. **Specialization** is the keyword
`"<moniker> Specialization"` (`"Dromai or Fai Specialization"` names two heroes); there is no moniker field.

**Legendary** is the keyword `"Legendary"` in `card_keywords` (91 cards), not a rarity: legendary cards
are printed in many rarities.

### Legality per format

Each card has booleans per format (`blitz_`, `cc_`, `commoner_`, `ll_`, `silver_age_`, `upf_` prefixes).
We use:

| Field               | Meaning                                                                                  |
|---------------------|------------------------------------------------------------------------------------------|
| `cc_legal`          | Legal in Classic Constructed. **Does not include bans or Living Legend.**                |
| `cc_banned`         | Banned in CC (51 cards, pitch-specific, e.g. all three `Ball Lightning`).                 |
| `cc_living_legend`  | Living Legend in CC (18 heroes, 18 non-hero cards such as `Nebula Blade`). Such cards keep `cc_legal: true`. |
| `cc_suspended`      | Suspended in CC; `false` on every card in v8.2.0.                                         |
| `silver_age_legal`  | Legal in Silver Age (SAGE).                                                               |
| `silver_age_banned` | Banned in SAGE (78 cards, including the heroes `Ira, Crimson Haze`, `Kano`, `Kayo`).      |

So a card is playable in CC when `cc_legal and not cc_banned and not cc_living_legend and not
cc_suspended`, and in SAGE when `silver_age_legal and not silver_age_banned`. There is no Living Legend
field for SAGE.

Heroes: adult heroes are CC heroes (`silver_age_legal: false` on all of them); young heroes (type `Young`)
are `cc_legal: false` and are the SAGE heroes. A few adult heroes are not CC legal either (e.g. `Fightmaster
Kox`, `Reya, the Unyielding`).

Sibling files at the same tag (not downloaded; `card.json` already has the current flags) hold the
**history**: `banned-cc.json`, `banned-silver-age.json`, `living-legend-cc.json`, `suspended-cc.json`. Each
entry has `card_unique_id`, `status_active`, `date_announced`, `date_in_effect`, `legality_article` (and
`planned_end` for suspensions).

### Card kinds (by `types`)

| Kind                    | How to recognize it                                    | Examples                                         |
|-------------------------|--------------------------------------------------------|--------------------------------------------------|
| Hero                    | `Hero` (145 cards; never also `Demi-Hero` or `Token`)  | `Kano, Dracai of Aether`; young: `Kano`          |
| Demi-Hero               | `Demi-Hero` (9 cards; never also `Hero`)               | `Arakni, Redback`, `Levia, Redeemed`, `Teklovossen, the Mechropotent` |
| Token                   | `Token` (41 cards, all pitchless, all `cc_legal: true`) | `Agility`, `Ash`, pitchless `Hyper Driver`      |
| Equipment zone          | `Head`, `Chest`, `Arms`, `Legs`                        | `Teklo Base Head`                                |
| Off-hand                | `Off-Hand` (29 cards, all pitchless, none weapons)     | `Arcane Lantern`, `Bastion of Duty`              |
| Quiver                  | `Quiver` (5 Ranger equipment)                          | `Driftwood Quiver`                               |
| Weapon                  | `Weapon` plus `1H` (37) or `2H` (74)                   | `Teklo Blaster` (2H), `Parry Blade` (1H)         |
| Evo / deck equipment    | `Equipment` + `Evo` + (`Action` or `Instant`), pitched | `Evo Battery Pack`, `Evo Atom Breaker`           |

Edge cases:

- **Equipment with no zone:** `Adaptive Alpha Mold`, `Adaptive Dissolver`, `Adaptive Plating` (Modular:
  equip to any zone) and `Nitro Mechanoid`; `Teklovossen, the Mechropotent` (a Demi-Hero) has no zone.
- **Weapon + Equipment:** `Parry Blade` (`Weapon`, `Equipment`, `1H`) and `Nitro Mechanoid` (`Weapon`,
  `Equipment`, `Item`, no hand subtype; it is the back face of `Construct Nitro Mechanoid`).
- **Action/Instant equipment:** 25 `Action` + `Equipment` cards and 13 `Instant` + `Equipment` cards, all
  Mechanologist `Evo` cards with a pitch. They are played from the deck and count in the match deck. There
  is no non-Mechanologist action equipment.

### Double-faced cards and back faces

Back faces are **separate entries** in `card.json` with their own name, types and legality. The link is on
the printings: each printing of a double-sided card has `double_sided_card_info`, a list of
`{other_face_unique_id, is_front, is_DFC}`:

- `other_face_unique_id` is a **printing** `unique_id` (not a card `unique_id`).
- `is_front` says whether *this* printing is the front.
- `is_DFC: true` marks a real double-faced (transforming) card. `is_DFC: false` marks two cards printed back
  to back (token pairs, the Arakni Agents of Chaos) and must be ignored for flipping.
- Only trust the **front** printing's pointer: some back printings point at themselves (e.g. every
  `Aegis, Archangel of Protection` back printing). `card-face-association.json` (not downloaded) lists the
  same `front_unique_id`/`back_unique_id` printing pairs.

A card that **flips into a Demi-Hero**: `Singularity` (red, `Mechanologist Action - Construct`, Legendary)
has front printings with `is_DFC: true` pointing at `Teklovossen, the Mechropotent` (`Shadow Mechanologist
Demi-Hero Equipment - Evo`). `Singularity` is the only deck card whose back face is a Demi-Hero.
`Levia, Redeemed` and `Blasmophet, Levia Consumed` are a DFC whose both faces are Demi-Heroes.

**Mutual-front pairs:** in card.json each face of that pair points at the other as a front, so the
printings cannot say which face is the back. Owner decision: `Levia, Redeemed` is the front and
`Blasmophet, Levia Consumed` the back face. `MUTUAL_FRONT_BACKS` in `cards/mapping.py` records it (front
name -> back name): Blasmophet maps with `is_back_face=True` (so only Levia counts toward the decklist) and
Levia's `back_face_types` come from Blasmophet. `map_cards` raises `ValueError` if only one of the two
names is in the data, and the slow pinned-data test fails if the back face stops being marked. It is the
only mutual-front pair in v8.2.0; re-check on card-data updates.

**Living Legend heroes:** `Card.living_legend` is `cc_living_legend` restricted to heroes (18 heroes in
v8.2.0). The 18 non-hero Living Legend cards (e.g. `Nebula Blade`) are only not CC legal. The flag is for
the M5 auto-archive of matchups whose hero retired (T85); `legality` is unchanged.

**Missing set:** "Usurp the Shadow Throne" (including `Soul of Existence`, the purple pitch-4 card) is in
neither v8.2.0 nor `develop` yet (open upstream PR #553), so no real card has pitch 4 for now.

Other true DFCs: `Figment of X` â†’ `X, Archangel of Y` (allies), `Invoke X` â†’ dragon allies, `Fabric of X`
â†’ equipment (`Fabric of Spring` â†’ `Fyendal's Spring Tunic`), `Construct Nitro Mechanoid` â†’ `Nitro
Mechanoid`, many Mystic cards â†’ `Inner Chi`. Back faces such as `Fyendal's Spring Tunic`, `Nitro Mechanoid`
and `Teklovossen, the Mechropotent` look like loadout equipment or weapons if taken alone.

## Open question 2: Silver Age legality

The database tracks Silver Age legality (`silver_age_legal`) and bans (`silver_age_banned`, with dated
history in `banned-silver-age.json`), heroes included. There is no separate season sit-out flag: hero
sit-outs appear to be recorded as SAGE bans that are later lifted (`Chane` banned 2026-02-06, lifted
2026-05-29; `Ira, Crimson Haze`, `Kano`, `Kayo` banned 2026-05-29). An override file (T67) is still needed
for changes announced after the pinned release (releases are months apart) and, if the tool must tell a
season sit-out from a permanent ban, to mark which is which.
