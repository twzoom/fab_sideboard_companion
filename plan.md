# FaB Sideboard Companion: Task Plan

## Context

`spec.md` describes the whole product: a Python engine with SQLite storage, a Streamlit UI and a WeasyPrint PDF. The
repo is still a skeleton: empty subpackages
`domain, cards, formats, importers, engine, changes, store (+migrations), pdf, ui`, empty test folders
`tests/{engine,importers,pdf,store,fixtures,cassettes}`, and `tests/test_smoke.py`. Tooling (uv, ruff, pyrefly, prek,
pytest with `--record-mode=none`, coverage at 85% or more with ui and migrations omitted) is already configured in
`pyproject.toml`.

The plan below breaks the spec into small sequential tasks in roadmap order (M1 to M6). Each task follows test-first:
write the named test, make it pass, then run `uv run pytest <test>` plus `uv run ruff check` and `uv run pyrefly check`.
All paths are relative to `src/fab_sideboard_companion/` (shortened to `pkg/`) or to `tests/`.

**Global Definition of Done for every task:** the named test passes; `uv run prek run --all-files` is green; there is no
coverage regression below 85%.

**Status tracking:** each task has a `- **Status:**` line: `Not started`, `In progress`, or `Done (YYYY-MM-DD)` plus any
notes the next task needs. A task with no status line has not been started. The next task to work on is the first one
that is not `Done`.

**Next up:** T28

---

## M1: Foundations (CC only)

### T1: Core enums

- **Files:** `pkg/domain/enums.py`, `tests/domain/test_enums.py`
- **Steps:** 1. `Format` (CC, SAGE). 2. `Pitch` (0 white for pitchless cards, 1, 2, 3, 4; 4 is the single purple card). 3. `EquipZone` (head, chest,
  arms, legs). 4. `HandUse` (one_handed, two_handed, off_hand). 5. `FlagLevel` (error, warning, info). 6. `TurnOrder`
  (first, second).
- **Done:** `test_enums.py::test_values_roundtrip_from_str` passes.
- **Status:** Done (2026-11-11). `Pitch` is an `IntEnum` WHITE=0 (pitchless cards, falsy: never `if pitch:`)/RED/YELLOW/BLUE/PURPLE (=4, one card in the game;
  T4/T5 should confirm how card.json encodes it and include it in the fixture) (use `pitch.name.lower()` for the color
  in T2); the others are `StrEnum`s with lowercase values (`Format` uses "CC"/"SAGE"). Test packages need an
  `__init__.py` with a docstring (`tests/domain/` added).

### T2: CardKey value object

- **Files:** `pkg/domain/cards.py`, `tests/domain/test_card_key.py`
- **Steps:** 1. A frozen `CardKey(name, pitch: Pitch)`; pitchless cards use `Pitch.WHITE`, never `None`. 2. Hashable
  and ordered by name, then pitch (white sorts first). 3. `__str__` gives "Name (red)", or just "Name" for white.
- **Done:** `test_card_key_identity_by_name_and_pitch` passes: same name with a different pitch gives keys that are not
  equal, and a white key is equal to itself. `test_sorting_mixes_white_and_pitched` passes.
- **Status:** Done (2026-11-11). `CardKey` is a `@dataclass(frozen=True, order=True, slots=True)` (not pydantic), so
  it works as a dict key / `Counter` key and as a field type in T3's pydantic `Card`. `pitch` defaults to
  `Pitch.WHITE`, so `CardKey("Name")` is a white card. A blank name raises `ValueError`. No int→`Pitch` coercion:
  T6 mapping must pass a real `Pitch`.

### T3: Card model + classification properties

- **Files:** `pkg/domain/cards.py`, `tests/domain/test_card.py`
- **Steps:** 1. A frozen pydantic `Card`: key, cost, power, defense, types, keywords, classes, talents, legendary,
  `equip_zone`, `hand_use`, `legality: dict[Format, bool]`, `banned: dict[Format, bool]`. 2. Properties: `is_hero`,
  `is_token`, `is_demi_hero`, `is_equipment`, `is_weapon`, `is_mech_action_equipment`, `flips_to_demi_hero`,
  `counts_toward_decklist`, `counts_in_match_deck`, `sideboardable`.
- **Done:** a parametrized `test_counting_table` covers every row of the spec's "What counts toward a decklist" table.
- **Status:** Done (2026-11-11). `Card` is a pydantic model with `frozen=True, strict=True, extra="forbid"`
  (frozen but not hashable because of the dicts: use `card.key`). Fields as planned plus one addition,
  `back_face_types` (type line of a double-faced card's back face, empty otherwise), which drives
  `flips_to_demi_hero`; T6 must fill it from the card's other face. All fields are required (no defaults), so
  T6 must set every one. Representation chosen ahead of T4, which T6 must match: `types`, `keywords`, `classes`,
  `talents`, `back_face_types` are `frozenset[str]` of lowercase slugs made with `domain.cards.to_slug`
  (casefold, whitespace runs to `-`, hyphens kept: "Attack Reaction" -> `attack-reaction`, "Demi-Hero" ->
  `demi-hero`); non-slugs are rejected. `types` holds every word of the type line (class, talent, type,
  subtypes), `classes`/`talents` repeat those on their own. Cost/power/defense are `int | None` (None for none
  or variable "X"). Strict mode: T6 must pass real `CardKey`, `Format`, `EquipZone`, `HandUse` instances and
  frozensets. A format missing from `legality`/`banned` means not legal/not banned. Classification is by type
  slugs: hero `hero`, token `token`, Demi-Hero `demi-hero`, weapon `weapon`; `is_equipment` = `equipment`
  without `action` (so action equipment such as Evo cards is a deck card and never loadout equipment);
  `is_mech_action_equipment` = class `mechanologist` + `action` + `equipment`. Match-deck cards are defined by
  exclusion (not hero/token/Demi-Hero/equipment/weapon), so any non-Mechanologist action equipment also counts. **Review fix (round 1, owner decision):** non-playable card.json entries are not deck cards: `Card.is_non_deck` (empty type line, or type `macro`, `placeholder-card` or `event`; set `_NON_DECK_TYPES`) makes `counts_toward_decklist` False, and `DeckList` rejects them with "not a playable card". `CardKey` now raises `TypeError` for a pitch that is not a `Pitch` (no coercion).

### T4: Card-database spike and pinning script

- **Files:** `scripts/fetch_cards.py`, `data/cards/VERSION`, `docs/card_data.md`
- **Steps:** 1. Choose a pinned release tag of flesh-and-blood-cards. 2. The script downloads `card.json` for that tag
  into `data/cards/<version>/`. 3. Document the fields used (pitch, types, keywords, legality, Living Legend, bans). 4.
  Record whether Silver Age legality exists (open question 2).
- **Done:** `uv run python scripts/fetch_cards.py` writes the file. `docs/card_data.md` answers open question 2, and the
  spec's checkbox is updated.
- **Status:** Done (2026-11-11). Pinned `v8.2.0` (latest release; SHA-256 checked) at
  `data/cards/v8.2.0/card.json` (~23 MB, gitignored via `data/cards/*/`; `data/cards/VERSION` is tracked). Details
  in `docs/card_data.md`. For T5/T6: one entry per name + pitch, printings nested; all scalars are strings;
  no pitch is `""` (never null/missing); **no pitch-4 card exists** in v8.2.0 (fixture can't include one);
  cost/power/defense `""` or variable (`X`, `XX`, `XXX`, `X1`, `X3`, `*`) -> `None`; Legendary is
  `"Legendary"` in `card_keywords`; no class/talent fields (split them out of `types` with a fixed list).
  Legality: `cc_legal` excludes neither bans nor LL, so CC-playable = `cc_legal and not cc_banned and not
  cc_living_legend and not cc_suspended`; SAGE = `silver_age_legal and not silver_age_banned` (young heroes
  are the SAGE heroes). Faces: back faces are separate entries; link via front printings'
  `double_sided_card_info` (`is_front`, `is_DFC: true` only; `other_face_unique_id` is a printing id; back
  printings can point at themselves). `Singularity` -> `Teklovossen, the Mechropotent` is the only deck card
  flipping into a Demi-Hero. **T3 assumptions refuted (T3 code unchanged, T6 must handle):** 13 Mechanologist
  `Instant` + `Equipment` Evo cards (e.g. `Evo Atom Breaker`) are deck cards but `is_equipment` treats them
  as loadout equipment (better test: `evo`, or pitched equipment); `Parry Blade` and `Nitro Mechanoid` are
  both Weapon and Equipment; `Quiver` (5 cards) and zone-less Modular equipment (`Adaptive Plating`) have no
  `EquipZone`/`HandUse`; back-face-only entries (`Nitro Mechanoid`, `Fyendal's Spring Tunic`, Teklovossen)
  would classify as loadout cards if loaded as standalone cards. For T67: overrides are needed only for
  post-release changes and to mark SAGE sit-outs vs bans (both appear as `silver_age_banned`). Data gap: the set
  "Usurp the Shadow Throne" (incl. `Soul of Existence`, the purple pitch-4 card) is in neither v8.2.0 nor `develop`
  yet (open upstream PR #553).
  Review follow-up (2026-11-12): the SHA-256 moved from the script to the tracked `data/cards/card.sha256`
  (`<sha256>  <version>/card.json`, `-text`); `fetch_cards.fetch` reads it at run time (`pinned_sha256`; a missing or bad pin is a clean `FetchError`).

### T5: Raw card JSON schema

- **Files:** `pkg/cards/schema.py`, `tests/fixtures/cards_sample.json` (about 30 hand-picked cards: hero, demi-hero,
  flip card, mech action equipment, 2H and 1H weapons, off-hand, legendary, token, three pitches of one name, a
  pitchless deck card, the purple pitch-4 card),
  `tests/cards/test_schema.py`
- **Steps:** 1. Pydantic models that mirror the raw JSON. 2. `extra="ignore"`, but required fields are strict. 3. A
  missing or blank pitch is valid (pitchless deck cards and equipment); an unknown pitch value fails. Confirm in T4 how
  card.json encodes no pitch.
- **Done:** `test_sample_parses` passes and `test_missing_required_field_fails_loudly` raises `ValidationError`.
- **Status:** Done (2026-11-11). `cards/schema.py`: `RawCard`, `RawPrinting`, `RawDoubleSidedInfo` (field `is_dfc`, alias `is_DFC`), base `RawModel` (`extra="ignore"`, strict, frozen); `RawPitch = Literal["", "1", "2", "3", "4"]` (missing -> `""`; null/other fails). All stats stay raw strings (default `""`); required: `unique_id`, `name`, `types`, the six legality booleans (`cc_legal/banned/living_legend/suspended`, `silver_age_legal/banned`), `printings` (printing: `unique_id`, `id`, `set_id`, optional `double_sided_card_info`). Other card fields (`color`, `health`, `traits`, `card_keywords`, `type_text`, ...) are modelled with defaults. Helpers: `load_raw_cards(path) -> list[RawCard]` and `parse_raw_cards(data)`. Fixture `tests/fixtures/cards_sample.json` (33 cards, verbatim, printings trimmed to 1-2; DFC cards keep a front DFC printing): heroes Dorinthea Ironsong, Aurora Shooting Star (LL), Kano (young, SAGE-banned), Dash Inventor Extraordinary (LL); Demi-Heroes Arakni Redback, Teklovossen; Singularity (legendary flip card), Construct Nitro Mechanoid + Nitro Mechanoid; Evo Battery Pack (Action+Equipment), Evo Atom Breaker and Evo Recall (Instant+Equipment), Teklo Base Head; weapons Teklo Blaster/Anothos (2H), Ball Breaker (1H), Parry Blade; Arcane Lantern (off-hand), Driftwood Quiver, Adaptive Plating (zone-less), Aether Ironweave (chest, SAGE-banned), Alluvion Constellas (chest), Aether Bindings of the Third Age (arms), Achilles Accelerator (legs); tokens Agility and pitchless Hyper Driver; Ball Lightning 1/2/3 (CC- and SAGE-banned); Goldfin Harpoon (pitchless deck card; replaced Crouching Tiger, which is Ephemeral and kept only as the Ephemeral example, 2026-11-11); Hyper Scrapper (cost X), Cosmic Awakening (power *), Aether Flare (SAGE-banned), A Drop in the Ocean (Legendary). No purple card exists, so pitch "4" is tested with synthetic data only. `_typos.toml` now excludes the fixture (random ids trip typos).

### T6: Raw-to-domain mapping

- **Files:** `pkg/cards/mapping.py`, `tests/cards/test_mapping.py`
- **Steps:** 1. Map each raw printing to a `Card`, deduplicating printings by `CardKey`. 2. Normalize keywords and types
  to lowercase slugs. 3. Map CC legality and bans. 4. Blank or missing pitch maps to `Pitch.WHITE`.
- **Done:** `test_mapping_sample` checks a few cards field by field, including the pitchless deck card (key has
  `Pitch.WHITE`, `counts_in_match_deck` is true).
- **Status:** Done (2026-11-11). `cards/mapping.py`: `map_cards(raws) -> dict[CardKey, Card]` (use this; it
  links double-faced cards and dedups by key, raising `ValueError` on conflicting duplicates or a card with two back
  faces), `map_card(raw, *, back_face_types, is_back_face)`, helpers `card_key`, `map_pitch` (blank -> WHITE, "4" ->
  PURPLE), `map_stat` (non-digit -> None). Class/talent lists: `CLASSES` (17) and `TALENTS` (12) frozensets in
  `cards/mapping.py`, hardcoded from v8.2.0 type words (`generic` is not a class; `pit-fighter`, `mercenary` are
  subtypes); extend them on card-data updates. **Owner decisions applied to T3's `Card`:**
  `is_mech_action_equipment` renamed to `is_deck_equipment` = `equipment` + (`action` or `instant`), any class
  (38 cards in v8.2.0, all count in the match deck); `is_equipment` = equipment that is neither deck equipment nor a
  back face. New required field `is_back_face: bool`: a card whose every printing is a DFC back printing (pointed at
  by a front `is_DFC` printing, or itself `is_front: false, is_DFC: true`); 23 in v8.2.0 (Teklovossen, Nitro
  Mechanoid, Archangel and dragon allies). Cards also printed standalone (`Fyendal's Spring Tunic`, `Inner Chi`)
  are not back faces. Back faces never count toward decklist/match deck, are not sideboardable and are not
  `is_equipment`/`is_weapon`, but `is_demi_hero` still holds (Teklovossen). `flips_to_demi_hero` now excludes
  Demi-Heroes (`Levia, Redeemed` <-> `Blasmophet, Levia Consumed` point at each other; both stay ordinary
  Demi-Heroes, open question for the owner). **Hands/zones (T12):** new `HandUse.QUIVER` for quivers (Ranger-only,
  takes a hand slot next to a bow; loadout rules are T12's); `1h`/`2h`/`off-hand` map to ONE/TWO_HANDED/OFF_HAND;
  zone-less Modular equipment (`Adaptive Plating`) gets `equip_zone=None, hand_use=None` (owner undecided); deck
  equipment keeps its `equip_zone`. **Legality (T10/T11):** both formats always present; CC `legality` =
  `cc_legal and not cc_living_legend and not cc_suspended`, `banned[CC]` = `cc_banned` (so a playable CC card is
  `legality[CC] and not banned[CC]`; LL and suspended are folded into "not legal", not kept apart); SAGE
  `legality` = `silver_age_legal`, `banned[SAGE]` = `silver_age_banned` (sit-outs appear as bans). Slow test
  `test_map_full_pinned_card_json` maps the pinned card.json when downloaded (skips otherwise).
  Follow-up (2026-11-11): owner decided `Levia, Redeemed` is the front and `Blasmophet, Levia Consumed` its back face.
  `MUTUAL_FRONT_BACKS` (front name -> back name) in `cards/mapping.py` marks Blasmophet `is_back_face=True` and fills
  Levia's `back_face_types`; `map_cards` raises `ValueError` if only one of the pair is in the data (it is the only
  mutual-front pair in v8.2.0). Both cards are in the fixture (35 cards). New `Card.living_legend: bool` (required):
  `cc_living_legend` and hero only (18 heroes; non-hero Living Legend cards stay False), `legality` unchanged; for T85.
  Review follow-up (2026-11-12, owner decision): new `Card.is_perched` (`perched` keyword + a hand use) is part
  of `is_equipment`, so the Perched companions `Polly Cranka` and `Sticky Fingers` (`Companion - Off-Hand Ally`)
  are off-hand loadout equipment, not deck cards. `Polly Cranka` (and its vault row) is in the fixtures.

### T7: CardDatabase loader

- **Files:** `pkg/cards/database.py`, `tests/cards/test_database.py`
- **Steps:** 1. `CardDatabase.load(version)`. 2. `get(key)`, `by_name(name)` (all pitches), `heroes(format)` (legal
  heroes). 3. Raise `UnknownCard` with fuzzy suggestions.
- **Done:** `test_lookup`, `test_unknown_card_suggests` and `test_legal_heroes_cc` pass against the fixture.
- **Status:** Done (2026-11-11). `cards/database.py`: `CardDatabase(cards: Mapping[CardKey, Card])`; classmethods
  `load(version, base_dir=None)` (reads `<base_dir or data/cards>/<version>/card.json`; `DEFAULT_DATA_DIR` is derived
  from the package location, fine for the src layout/editable install), `from_path(path)`, `from_raw(raws)`.
  Methods: `get(key)`, `by_name(name)` (all pitches, sorted, case-insensitive fallback), `suggest(name)` (up to 3
  case-insensitive `difflib` matches), `heroes(fmt)` (hero, not back face, `legality[fmt]` and not `banned[fmt]`,
  sorted), plus `len`, `in`, and iteration over cards sorted by key. Errors: `UnknownCardError(LookupError)` with
  `.suggestions` (also exported as the alias `UnknownCard`, because lint rule N818 wants the Error suffix on the class
  and noqa is banned); a known name with an unknown pitch suggests its existing keys. `CardDataMissingError`
  (a `FileNotFoundError`) tells the user to run `uv run python scripts/fetch_cards.py`. **Tests:** use the session
  fixture `card_db` from `tests/conftest.py` (the sample fixture as a `CardDatabase`). In the fixture only Dorinthea
  is a CC hero (Aurora and Dash are Living Legends; Kano is young, not CC legal, and SAGE-banned, so no SAGE hero).
  Review follow-up (2026-11-12): `load` hash-checks card.json against `<base_dir>/card.sha256` before parsing
  (`check_card_data`, `pinned_card_sha256`; new `CardDataError(ValueError)` names `scripts/fetch_cards.py`);
  `from_path`/`from_raw` don't check (fixtures). Tests calling `load` on a tmp dir must write `card.sha256`.
  A legality/card-version consistency check (area 6) fits in `load` after both pins are read.

### T8: Flag model

- **Files:** `pkg/domain/flags.py`, `tests/domain/test_flags.py`
- **Steps:** 1. `Flag(level, code, message, subject, fingerprint)`. The fingerprint is a stable hash of the condition,
  used later by acknowledgments. 2. `FlagSet` helpers: `errors`, `warnings`, `blocking(acked)`.
- **Done:** `test_fingerprint_stable_and_condition_sensitive` passes.
- **Status:** Done (2026-11-11). `domain/flags.py`: frozen slotted `Flag(level, code, message, subject, fingerprint)`; build with
  `Flag.create(level, code, message, subject, condition=...)`, which sets `fingerprint = fingerprint_of(code, condition)` (sha256 hex over
  canonical JSON, so stable across runs). A condition is plain data: None/bool/int/str, enums, `CardKey`, and nested
  set/frozenset (order-insensitive), Mapping (order-insensitive), list/tuple (ordered); floats raise `TypeError`. Build it from
  facts, never from the message, e.g. stacking = `condition={"rules": frozenset({rule_id_a, rule_id_b})}` (pair of rule ids), copy
  limit = `{"card": key, "count": n, "max": m}`. `FlagSet(iterable)` is immutable/hashable, dedupes, iterates in deterministic
  order (error, warning, info, then code/subject), has `errors`/`warnings`/`infos` (tuples), `blocking(acked=())` (errors + unacked
  warnings; acked is a collection of fingerprint strings), `|`, `len`, `in`.

### T9: Format rules

- **Files:** `pkg/formats/rules.py`, `tests/formats/test_rules.py`
- **Steps:** 1. A frozen `FormatRules` with fields max_decklist, min_match_deck, exact_match_deck, max_copies,
  legendary_copies. 2. Add `CC` now; SAGE comes in T66. 3. `rules_for(Format)`.
- **Done:** `test_cc_rules_values` passes.
- **Status:** Done (2026-11-11). `formats/rules.py`: frozen slotted dataclass `FormatRules(max_decklist, min_match_deck, exact_match_deck, max_copies, legendary_copies)`, constant `CC_RULES` (80, 60, None, 3, 1) and `rules_for(fmt) -> FormatRules`. SAGE raises `NotImplementedError` (message mentions T66); T66 adds `SAGE_RULES` (55, 40, exact 40, 2, 1) and the `rules_for` branch, and must update `test_sage_rules_not_yet_supported`. `min_match_deck` = `exact_match_deck` for SAGE; the fat-deck exception (CC match deck over 60) is not a field, T11/T42 must handle it. Tests: `test_cc_rules_values`, `test_sage_rules_not_yet_supported`.

### T10: DeckList model

- **Files:** `pkg/domain/decklist.py`, `tests/domain/test_decklist.py`
- **Steps:** 1. `DeckList`: hero, plus zones `main`, `default_loadout`, `side_cards`, `side_equipment`, `demi_heroes`,
  each a `Counter[CardKey]`. 2. Methods `decklist_total`, `match_deck_count`, `total_copies(key)`, `sideboard`. 3.
  Tokens are rejected on construction (the importer drops them).
- **Status:** Done (2026-11-11). `domain/decklist.py`: `DeckList(hero, db, *, main=, default_loadout=, side_cards=,
  side_equipment=, demi_heroes=)` (kwargs typed by `ZoneCounts` TypedDict; each a `Mapping[CardKey, int]`, omitted =
  empty). A frozen, hashable value (equality = hero + zones); zone properties (`main`, `default_loadout`, `side_cards`,
  `side_equipment`, `demi_heroes`, `sideboard`) return fresh `Counter` copies; `decklist_total` and `match_deck_count`
  are properties, `total_copies(key)` a method. **Card data** is supplied once, at construction (a `CardDatabase`, not
  kept): cards are classified into zones then, so counting needs no card data afterwards. Zone semantics: `main` =
  Fabrary main-deck deck cards incl. Evo Action/Instant equipment and flip cards (`Card.counts_in_match_deck`);
  `default_loadout` = main-deck loadout equipment/weapons (`is_equipment`/`is_weapon`, possibly more than the slots
  allow; T12 picks); `side_cards`/`side_equipment` likewise for the sideboard; `demi_heroes` = Demi-Heroes.
  `match_deck_count` = size of `main` (the default match deck; sideboard is not in it). Raises `DeckListError`
  (`ValueError`) for tokens, back faces, heroes in a zone, a non-hero `hero`, counts < 1 or a card in the wrong
  zone (importers must classify before building); `UnknownCardError` for unknown cards. The same key may appear in
  several zones (e.g. main + side); `total_copies` sums them. Not validated: format, sizes, copy limits, legality (T11).
- **Done:** `test_totals_follow_spec` checks decklist and match-deck counts on a mixed deck containing mech equipment, a
  demi-hero and a flip card.

### T11: Deck-level validation

- **Files:** `pkg/formats/validate.py`, `tests/formats/test_validate_deck.py`
- **Steps:** 1. Exactly one hero. 2. Decklist over the maximum is an error; under it is a warning. 3. Copy limits by
  `CardKey`, with legendary capped at 1. 4. Illegal or banned card is an error. 5. Owner decision (reversed
  2026-11-11): every card's classes and talents must fit the hero's, per the official deckbuilding rules (generic,
  hybrid, Specialization, Essence).
- **Done:** `test_deck_validation_cases` passes, parametrized with one case per rule.
- **Status:** Done (2026-11-11). `formats/validate.py`: `validate_deck(decklist, db, fmt) -> FlagSet` (the card db is
  an argument, as in T12/T13; SAGE raises `NotImplementedError` via `rules_for` until T66). Codes (module
  constants, all errors except the size warning): `deck.hero_not_legal` / `deck.hero_banned` (deck hero; condition
  card+format), `deck.decklist_too_large` (error) / `deck.decklist_under_max` (warning; condition total+max, subject
  `"decklist"`), `deck.too_many_copies` (`total_copies` over all zones; card+count+max), `deck.card_not_legal` /
  `deck.card_banned` (card+format), `deck.supertype_mismatch`, `deck.specialization_mismatch`,
  `deck.mentor_needs_young_hero` (card+hero), `deck.not_in_card_pool` (Ephemeral/Incarnate; card+keyword). Card
  subjects are `str(key)`. Match-deck size is not checked here (T42). **Reusable for T42/T68/T69:**
  `legality_flags(card, fmt)` (hero codes when the card is a hero, so T69 can call it on the opponent hero or use
  its own code), `copy_limit(card, rules)` (None = Unlimited keyword, `legendary_copies` for Legendary),
  `copy_limit_flag(card, count, rules)`, `card_pool_flags(card, hero)`, `hero_supertypes`, `specializations`,
  `has_moniker`. **Class/talent rule (CR on rules.fabtcg.com):** card supertypes = classes | talents (2.11.6,
  `Card.supertypes`), generic = none (2.14.1a); a card fits if its supertypes are a subset of the hero's (1.1.3) plus
  the hero's Essence supertypes (8.3.16); a hybrid card fits if either side does (1.1.3b/2.14.1b); split cards
  (`A // B`) need both halves' supertypes; `[X] Specialization` needs the hero's moniker X (8.3.7, 2.7.3; moniker
  taken as a whole-word run in the name before the first comma, `Dromai or Fai` names two); Mentor needs a young
  hero (8.1.10a); Ephemeral/Incarnate can't be in a deck (8.3.21a/8.3.46a). Applies to every zone incl.
  equipment, weapons and Demi-Heroes. Not applied (hero text, reported to the owner): Shiyana (any
  specialization), Brutus (clash cards of any class), The Librarian (Tome cards), Emperor (red cards only),
  Brevant (any number of Chivalry), Ruu'di. **Mapping:** new required `Card` fields `hybrid_supertypes`
  (two sets from the ` / ` in `type_text`, `()` otherwise; `map_hybrid` raises on an unreadable line) and `essence`
  (`map_essence`, joins Bravo's comma-split keyword); `SUPERTYPES` in `cards/mapping.py`. Fixture: added 7 verbatim
  cards (A Bit off the Side, Glistening Steelblade, Blood on Her Hands, Sink Below, Hala Goldenhelm, Comet Storm //
  Shock, Copper Cog; 44 cards). Tests: `tests/formats/test_validate_deck.py`.
  Ephemeral/Incarnate being errors and the moniker = words-before-first-comma heuristic are confirmed by the owner.
  **Follow-up (2026-11-11):** Emperor's restriction is now applied: `domain/hero_restrictions.py`
  (`HERO_RESTRICTIONS` keyed by exact hero name, `HeroRestriction(allowed_pitches, phrase)`,
  `restriction_violated(hero, card)`), flag `deck.hero_restriction` (error; condition card+hero+allowed_pitches),
  raised from `card_pool_flags`. Text of `Emperor, Dracai of Aesir`: "You may only have red cards in your deck."
  Interpretation: applies to deck cards (`counts_in_match_deck`) in main and sideboard; equipment, weapons and
  Demi-Heroes are exempt; pitchless cards are not red, so they are errors. Slow test
  `tests/domain/test_hero_restrictions.py` checks the phrase against the pinned card.json. Owner decision: Shiyana,
  Brutus, The Librarian, Brevant and Ruu'di are NOT to be handled (not SAGE-relevant). Fixture: added Emperor
  verbatim (2 printings) and Goldfin Harpoon (pitchless, non-Ephemeral Pirate Ranger Arrow attack, CC and SAGE
  legal) as the pitchless deck card, replacing Crouching Tiger in the T5/T6 tests (Crouching Tiger stays for the
  Ephemeral cases); 46 cards. Note Emperor is not CC legal (Blitz only), so CC decks with him also raise
  `deck.hero_not_legal`.
  **Review round 1 (2026-11-12):** owner decision: a type line naming a hero moniker restricts the card to heroes
  with that moniker, like Specialization. New required `Card.named_heroes` (slugs), filled by `map_cards` via
  `hero_monikers(raws)` (each hero's name before the first comma, or the whole name) and
  `map_named_heroes(raw, monikers)` (runs of type words, not crossing ` - `/` / `/` // `; heroes name none;
  `map_card(..., monikers=)` defaults to none, so a card set without the named hero leaves the card free). Flag
  `deck.named_hero_mismatch` (error; card+hero), independent of the class/talent check, every zone. Pinned v8.2.0:
  Sticky Fingers (scurv), Polly Cranka (puffin), The Hand that Pulls the Strings (arakni); nothing else matches
  (`Omens of the Third Age` is a macro and only "of"/"the" coincide, which are no whole moniker). Known gap: a
  moniker that is only a prefix of a comma-less name (`Data Doll` of `Data Doll MKII`) is not derived; no type line
  needs it. Messages now show readable names (`display_name`: `"data-doll"` -> `"Data Doll"`, `"ruu'di"` ->
  `"Ruu'di"`; "a Kassai Specialization", "class/talent Assassin/Chaos"). Fixture: added Scurv, Stowaway and
  Sticky Fingers verbatim (+ vault rows); 63 cards; `card_db.heroes(SAGE)` is now Kano and Scurv. Tests also cover
  Emperor with Evo deck equipment (restricted) and Singularity (allowed) and equipment copies across zones.
  **Review round 2 (2026-11-12):** `hero_monikers` also takes every moniker named by a Specialization keyword
  (`boltyn`, `victor`, `genis`, `data-doll`, ...), so monikers that are only part of a hero's name are known; the
  Data Doll gap above is closed. Pinned data: still exactly the 3 cards above. Fixture: added Puffin verbatim (+
  vault row; 64 cards), so Polly Cranka is Puffin-only in tests; `card_db.heroes(SAGE)` is Kano, Puffin, Scurv.

### T12: Loadout model + slot validation

- **Files:** `pkg/domain/loadout.py`, `tests/domain/test_loadout.py`
- **Steps:** 1. `Loadout` maps zones and two hand slots to a CardKey. 2. `validate(loadout, cards)`: at most one item
  per zone; hands hold one 2H or up to two 1H/off-hand items. Owner decisions: a quiver (`HandUse.QUIVER`,
  Ranger-only) may sit in a hand/weapon zone in addition to a bow (a 2H weapon), an exception to "2H fills both
  hands". Modular zone-less equipment (e.g. `Adaptive Plating`, `equip_zone=None`) automatically takes an unfilled
  equipment zone (head/chest/arms/legs); if there are not enough unfilled zones for all of them, that configuration
  gets an error flag.
- **Done:** `test_loadout_slots` covers a legal loadout, 2H + 1H (error), and two head items (error).
- **Status:** Done (2026-11-11), before T11 (T11 deferred while the owner decides its scope). `domain/loadout.py`:
  frozen slotted `Loadout(head=, chest=, arms=, legs=, hands=(), modular=())`; zone fields are `CardKey | None`,
  `hands` (weapons, off-hands, quivers; a 2H weapon listed once) and `modular` (zone-less Modular equipment) are
  tuples sorted on construction, so equality ignores order and duplicates (two copies of a 1H) are kept. Views:
  `zone(EquipZone)`, `zones` (filled, zone order), `free_zones`, `items` (all keys with repeats, for T39/T42's
  "item must be in the decklist", which `validate` does not check). Build new loadouts with
  `dataclasses.replace` (T39: equipping a 2H = `replace(lo, hands=(weapon,))`). A `Loadout` may hold illegal
  configurations (needed to express "two head items" = a head card in another zone slot). `validate(loadout, db:
  CardDatabase) -> FlagSet` (same card-data type as T10; unknown keys raise `UnknownCardError`), errors only, codes
  as module constants: `loadout.not_loadout_item` (deck equipment, back faces, deck cards; condition card+slot),
  `loadout.wrong_zone` (card in a slot its data does not allow; card+slot), `loadout.zone_overfull` (two items whose
  card zone is the same; zone+sorted cards), `loadout.hands_overfull` (sorted hand cards), `loadout.too_many_quivers`,
  `loadout.modular_overflow` (modular cards + free-zone count). Subjects: zone name, `"hands"`, `"modular"`. Hands:
  2H costs 2 slots, 1H/off-hand/quiver 1; one quiver is free beside a 2H weapon with the `bow` subtype (all bows in
  v8.2.0 are 2H; a quiver beside a non-bow 2H is overfull); at most one quiver; Ranger restriction not checked.
  Modular: a modular card may also sit in an explicit zone slot (for T39 "X in chest"); `assign_modular(loadout) ->
  ModularAssignment(placed=((key, zone), ...), unplaced=(...))` places sorted modular keys into free zones in zone
  order (head, chest, arms, legs), for display/PDF. T13 can build its `Loadout` from main equipment by card data
  (`equip_zone`/`hand_use`/modular) and use `validate` to detect overflow. Fixture: added `Dreadbore` (2H bow,
  verbatim; 36 cards). Tests: `test_loadout_slots` (parametrized), `test_modular_assignment_is_deterministic`,
  `test_fingerprint_follows_condition`, `test_loadout_views`, `test_unknown_card_raises`.
  Follow-up (2026-11-11): `validate(loadout, db, hero: CardKey)` now takes the hero (required; a non-hero raises
  `ValueError`). Hero slot exceptions live in `domain/hero_slots.py`: `SlotRules(weapon_zones=2, weapons_allowed=True,
  phrase="")`, `slot_rules(hero_card)`, and the explicit table `HERO_SLOT_EXCEPTIONS` keyed by exact hero name:
  Kayo, Kayo Armed and Dangerous ("You have 1 weapon zone."), Kayo Strong-arm, Kayo Underhanded Cheat ("You start the
  game with 1 weapon zone.") -> 1 hand slot; Bolfar, Bear Hands ("You can't equip weapons.") -> no weapons (off-hands
  and quivers allowed). Taylor (not SAGE-legal; "equipment of any class or talent") is deliberately not handled
  (owner decision 2026-11-11: ignore for now). `HAND_SLOTS` moved there. New error code `loadout.weapon_not_allowed`
  (one per weapon key; card+hero); `loadout.hands_overfull` condition now also holds `slots`. `Loadout.with_zone(zone, key)` returns a copy
  with one zone slot set (T39). New `empty_slot_flags(loadout, pool, db, hero) -> FlagSet`: WARNING
  `loadout.empty_slot` per slot (zone name or `"hands"`; condition slot + sorted distinct candidates) when an
  available pool copy (pool count minus equipped) could be added and the loadout stays legal; hands count as empty
  only when they use fewer slots than the hero has (a missing quiver beside a bow is no warning; Gravy Bones'
  Compass + a 2H is no warning); modular items take free zones first; non-loadout pool keys are ignored; an illegal
  loadout gets no warnings. Fixture: added Kayo Armed and Dangerous, Bolfar, Gravy Bones Shipwrecked Looter,
  Compass of Sunken Depths, Talishar the Lost Prince (49 cards). Tests: `tests/domain/test_hero_slots.py` (slow
  test checks each phrase against the pinned card.json and that no unlisted hero mentions "weapon zone",
  "can't equip" or "equipment zone").
### T13: Default loadout derivation

- **Files:** `pkg/domain/loadout.py`, `tests/domain/test_default_loadout.py`
- **Steps:** 1. `derive_default(main_equipment, choice=None)` returns either a `Loadout` or `NeedsChoice(options)` when
  slots overflow. 2. An explicit choice must be a subset of the main equipment. Same owner decisions as T12:
  zone-less Modular equipment takes an unfilled zone (too many is an error flag); a quiver sits beside a bow.
- **Done:** `test_overflow_requires_choice` and `test_choice_applied` pass.
- **Status:** Done (2026-11-11), before T11 (still deferred). `domain/loadout.py`: `derive_default(main_equipment,
  cards: CardDatabase, choice=None) -> Loadout | NeedsChoice` (the card db is an extra argument, as in T12's
  `validate`). Each key goes where its card data says (`hand_use` -> `hands`, `equip_zone` -> that zone slot, else
  `modular`); copies are kept. **Choice shape:** `LoadoutChoice = Mapping[CardKey, int]`, a multiset of selected
  main-equipment keys (placement follows from card data, so keys + counts are enough); T21 stores
  `default_loadout_choice` as (key, count) rows/JSON like a zone, `None` = no choice; `Counter(loadout.items)` turns
  a `Loadout` into a choice. Without a choice: the `Loadout` when legal, else `NeedsChoice(options, fixed)`:
  `options` = `LoadoutConflict(subject, candidates, flags: FlagSet)` in order head, chest, arms, legs, hands,
  modular (subjects = flag subjects; candidates sorted with repeats; flags are T12's `loadout.zone_overfull` /
  `hands_overfull` / `too_many_quivers` / `modular_overflow` with their messages); the `modular` conflict's
  candidates are the modular items plus every zoned item (leaving a zone free also makes room); `fixed` = keys in
  no conflict. T56 can show one picker per option plus `fixed`, build a choice and call `derive_default` again.
  With a choice: the chosen keys alone form the loadout when legal (a non-stale choice is applied even without
  overflow). ~~A choice not in the main equipment or that does not fit raises `DefaultLoadoutError`.~~ (Superseded
  by the follow-ups below: stale/illegal choices no longer raise.) Errors: `DefaultLoadoutError` (`ValueError`) for
  counts < 1 or a non-loadout key; `UnknownCardError` for unknown cards. T18 passes `DeckList.default_loadout`;
  on `NeedsChoice` the deck needs a stored choice (T56). T33 `default_config` should call it with the deck's stored
  choice. ~~A stale choice raises, so T33/M5 must catch it.~~ (Superseded: see the stale-choice follow-ups.)
  Refactor: `_zone_overfull_flag` shared by `validate` and derivation. Tests: `tests/domain/test_default_loadout.py`
  (`test_overflow_requires_choice`, `test_choice_applied`, fits/modular/quiver/bad-choice cases).
  Follow-up (2026-11-11): `derive_default(main_equipment, db, hero: CardKey, choice=None) -> DerivedLoadout |
  NeedsChoice` (hero exceptions apply, e.g. Kayo's two 1H items overflow). `DerivedLoadout(loadout, flags: FlagSet,
  dropped: tuple[CardKey, ...])` replaces the bare `Loadout`; `flags` = `empty_slot_flags` with pool = main
  equipment, plus an INFO `loadout.choice_dropped` (subject `"loadout"`, condition the dropped keys). **Stale choice:**
  choice keys/excess copies not in the main equipment are dropped (never looked up, so cards gone from the data are
  fine) and listed in `dropped`; if the rest is legal it is the loadout (~~honoured even when nothing overflows~~; since
  review round 1 a stale choice is ignored when nothing overflows or nothing is left, see below), otherwise (stale or illegal choice) the result is the no-choice `NeedsChoice`, which now also
  carries `dropped` and `flags`. `DefaultLoadoutError` only for counts < 1 and non-loadout main-equipment keys.
  T33/M5 no longer need to catch a stale choice; they should forget/update the stored choice when `dropped` is
  non-empty.
  Follow-up 2 (2026-11-11): `empty_slot_flags` now emits three WARNING kinds. `loadout.empty_slot` (zones/hands) is
  unchanged except it no longer lists spare modular items. New `loadout.unused_quiver` (subject `"quiver"`,
  condition `{bow, candidates: sorted quivers}`): a bow is equipped, no quiver is, and an available quiver would
  legally sit beside it (no warning without a bow, with a quiver equipped, or when illegal for the hero). New
  `loadout.spare_modular` (one per spare modular key, subject = str(key), condition `{card, zones: open zone names
  in zone order}`): replaces the per-zone listing, so an ack lapses when the open zones change. Zoned items keep the
  per-zone `empty_slot`. Taylor's rule is deliberately not handled (noted under T12).
  Review round 1 (2026-11-12, A4-1..A4-4): **Stale choice (owner decision 2026-11-12):** a stale choice (some keys
  dropped) is ignored, as if there were none, when nothing of it is left or when the main equipment no longer
  overflows (so: `NeedsChoice` again, or the full main equipment); the `choice_dropped` info flag and `dropped` are
  still reported. A partly stale choice whose rest is legal while main still overflows is the loadout; a rest that
  does not fit asks again. A non-stale explicit choice is still honoured without overflow (owner
  confirmed 2026-11-12). **Empty slot vs modular:** `loadout.empty_slot` is emitted only for zones still open after
  `assign_modular` (what UI/PDF show). A zoned spare whose zone holds a modular item is listed on the first open
  zone's warning (where the modular item would move), message "X could fill head, moving Adaptive Plating to legs",
  condition key `displacing` (sorted keys, present only when non-empty; `candidates` stays the direct ones, so T42/T56
  add both kinds by card data). Tests: `tests/domain/test_loadout_properties.py` (slow hypothesis test over fixture
  loadout items incl. Polly Cranka x Dorinthea/Kayo/Bolfar/Gravy Bones: derived loadouts legal sub-multisets,
  warnings name exactly the addable spares, `fixed` + conflict candidates = main).
  Review round 2 (2026-11-12, A4-5): with two or more different modular items they shift along the zones, so the
  `displacing` message names the item `assign_modular` actually puts in the open zone ("... shifting modular items
  so Adaptive Plating moves to legs" when it is not the displaced one). Fixture: added `Adaptive Dissolver`
  (verbatim, + vault row); the property test draws it too.
  Follow-up (2026-11-12, owner statements): extra copies of a weapon or equipment piece are normal (a hero may bring
  3x a 1H weapon with 2 hands; the format copy limit and Legendary 1 still apply). If the largest legal selection of
  a zone or of the hands is the same whatever the user picks (copies of one key; a bow with 2 copies of one quiver),
  `derive_default` applies it with no `NeedsChoice` and no flag (`_trim_copies`/`_forced_hands`). A hero who can
  equip none of the cards (Bolfar with only weapons, Kayo with only 2H weapons) is still asked; mixed candidates
  (3x Ball Breaker + Parry Blade) too. Kayo + Anothos + Ball Breaker equips the Ball Breaker (Anothos is a spare). Kayo + bow + quiver
  resolves to the quiver only, but that is reachable only in an already-illegal deck: bow and quiver are Ranger
  cards, so T11's card-pool check flags them for Kayo (Brute).
  Modular conflicts are unchanged: a pure-copies modular overflow needs 5+ copies, impossible under CC 3 / SAGE 2.
  **Spares (owner decision):** `DerivedLoadout.spares` (sorted, with repeats) = main equipment minus equipped items
  on every path (trim, choice, stale choice); `NeedsChoice.spares` = the copies no choice could keep (`fixed` +
  candidates + `spares` = main). Spares are sideboard equipment: the sideboard equipment pool is
  `DeckList.side_equipment` + `spares` (DeckList itself still mirrors the import). A non-stale choice that does not
  fit is ignored silently when the trimmed main fits (no flag).

### T13a: Legality from the official card vault

- **Files:** `scripts/fetch_legality.py`, `pkg/cards/legality.py`, `pkg/cards/mapping.py`, `pkg/cards/database.py`,
  `data/cards/legality/vault-<date>.json`, `data/cards/legality.sha256`, `tests/fixtures/legality_sample.json`,
  `tests/cards/test_legality.py`, `tests/scripts/test_fetch_legality.py`, `docs/card_data.md`
- **Steps:** 1. Fetch a CC and SAGE legality snapshot from Legend Story Studios' card vault
  (cardvault.fabtcg.com, undocumented API; politely, few requests) and pin it by SHA-256. 2. Pydantic schema for the
  snapshot; mapping takes `Card.legality` / `Card.banned` from it and keeps the community data (v8.2.0) for everything
  else. 3. Match vault cards by name + pitch (normalized, never by slug); cards missing from the vault fall back to the
  community flags. 4. Owner-verified facts as tests: SAGE benches Chane, Briar, Oldhim, Oscilio; Kano, Kayo, Ira are
  legal (community v8.2.0 has it backwards).
- **Done:** `test_legal_heroes_sage` and the fetch-script tests (mocked HTTP) pass; the snapshot is committed.
- **Status:** Done (2026-11-11). **Snapshot:** `data/cards/legality/vault-2026-11-11.json` (5,389 vault cards, one
  per line, ~0.5 MB, committed; `!data/cards/legality/` in `.gitignore`), pinned by `data/cards/legality.sha256`
  (`<sha256>  <path>`; not `LEGALITY`, which clashes with the `legality/` folder on Windows; both are `-text` in
  the new `.gitattributes` so autocrlf cannot break the hash). 83 requests: 6 pages
  of all cards, 5 + 4 pages of the CC/SAGE legal lists, 68 hero card pages. `cards/legality.py`: `VaultCard`
  (`card_id`, vault `name`, `pitch` 0-4, `cc`/`sage` in `legal|not legal|banned|restricted`, `checked`,
  `living_legend`), `LegalitySnapshot` (`source`, `fetched`, `community_version`, `requests`, `cards`),
  `normalize_name`/`vault_key`, `VAULT_NAME_ALIASES`, `LegalityIndex` (duplicates merge when `cc`, `sage`,
  `living_legend` and `checked` agree, else `LegalityError`), `load_snapshot`, `load_pinned_snapshot(data_dir)`
  (hash-checked). `CardDatabase.load(version)` now loads the pinned snapshot and raises `LegalityError` unless its
  `community_version` equals `version` (owner decision 2026-11-12: a card-data bump needs a new snapshot); `from_path(path, legality=None)` / `from_raw(raws, legality=None)` take a snapshot
  path or object (without one, community flags as before); `map_cards(raws, legality: LegalityIndex | None)`,
  `map_card(..., vault=None)`. New required `Card.legality_source: LegalitySource` (`VAULT`/`COMMUNITY`, in
  `domain/enums.py`). **Mapping:** `legal`/`restricted` -> legal; `banned` -> legal + banned; `not legal` -> not
  legal; a Living Legend (community `cc_living_legend`, or a checked hero that is not legal in CC but legal in the
  vault's Living Legend format) is "not legal (Living Legend)" in CC, never banned; `Card.living_legend` = hero and
  that and not CC legal (26 heroes: 18 + 8 new, e.g. Dash I/O, Kayo Armed and Dangerous). Statuses of non-heroes
  missing from a legal list are inferred (banned if community-programmatically legal, else not legal); see
  `docs/card_data.md`. **Missing from the vault:** 24 DFC back faces plus `Bank Breaker`, `Inner Chi`
  (`KNOWN_MISSING` in the script) and `Intellect Penalty` (a Macro, not a deck card, so it never blocks) use
  community flags; the script refuses to write if any other hero or decklist card is unmatched. 23 name mismatches all handled by normalization plus one alias (`Ezy Sqeez` ->
  `Ez Sqeez`). Diffs vs v8.2.0: CC 41 cards (13 heroes no longer legal, 15 bans, 4 unbans, 9 newly legal incl. Hala
  Goldenhelm), SAGE 126 (98 bans incl. the 4 benched heroes, 16 unbans incl. Kano/Kayo/Ira, 12 newly legal).
  **Fixture:** `tests/conftest.py` `card_db` = sample cards + `tests/fixtures/legality_sample.json`; added Chane,
  Briar, Oldhim, Oscilio (young, SAGE-benched), Brand with Cinderclaw (red; CC-unbanned) and Nebula Blade (non-hero
  Living Legend, CC not legal) verbatim (57 cards). Kano is now the only SAGE hero in the fixture; Kayo, Armed and
  Dangerous is a CC Living Legend; Hala Goldenhelm is CC legal (the "card not legal" validation case uses Nebula
  Blade). **For T67:** the override file layers over the vault legality (not the community flags); overrides are
  for post-snapshot changes and sit-out vs ban (the vault shows benched heroes as `banned`). **For T82:** the update
  check should re-fetch both sources (community release and a new vault snapshot via `scripts/fetch_legality.py`)
  and diff legality per format; `report()` in the script already lists differences. **For T85:** benched SAGE heroes
  show as SAGE banned (`legality` True, `banned` True), Living Legends as CC not legal with `living_legend`;
  archive/restore works the same on these flags.

### T14: Fabrary discovery spike (manual)

- **Files:** `docs/fabrary.md`
- **Steps:** 1. Follow the spec's steps in browser devtools. 2. Record the endpoints, required headers, deck-id format,
  and how equipment is placed in main vs. side (open question 4). 3. Record the matchup payload shape and whether it
  carries notes and loadout data (open question 1).
- **Done:** the doc exists, and open questions 1 and 4 are answered in `spec.md`.
- **Status:** Done (2026-11-12). Owner captured Deck 1 (Zyggy, 22 matchups) and Deck 2 (Levia with Levia, Redeemed)
  in devtools, plus Deck 1's PDF and text exports. Findings in `docs/fabrary.md` (named `fabrary.md`, not
  `fabrary_api.md`, since it covers the exports too). **The API (AppSync GraphQL `getDeck`) has everything, but its
  firewall returns 403 to non-browser clients, so the importer reads Fabrary's exports instead** (owner decision):
  the text export (decklist + deck link, main and side merged) and the PDF export (per-matchup +/- lines against the
  default, turn order, size, notes; personal data on page 1). Owner decisions: main/side is inferred from the PDF
  matchups and confirmed by the user, carried over on syncs; matchup names map to heroes by full name or unique
  moniker, otherwise the user picks one or more heroes or skips; Fabrary turn order is imported; main deck size is
  free (under, at or over 60); T15-T20 reworked below; per-turn-order / deck-type / player plans and class or
  archetype targets are future work. Captures (HAR, raw JSON, unredacted PDF) live outside the repo.

### T15: Fabrary export fixtures

- **Files:** `tests/fixtures/fabrary/` (`deck1.txt`, `deck1.pdf`, `deck2.txt`, `deck1_split.json`),
  `tests/importers/conftest.py`
- **Steps:** 1. Add the owner's text exports (footer link replaced by the placeholder id from `docs/fabrary.md`:
  no real deck links anywhere in the repo, they break when decks are deleted) and the owner's redacted Deck 1 PDF
  export (verify with a text dump and the PDF metadata that no name, GEM ID or pronouns remain). Source files are in the session
  scratchpad `fabrary/` folder (`deck1.txt`, `deck2.txt`, `deck1.pdf`, `deck1_getDeck.json`). 2. `deck1_split.json`: the true main/side
  counts per card from the T14 API capture (card name, pitch, main, side only; no ids, prices or author data), as the
  answer key for split inference. 3. Make sure the pinned card data knows every card in the fixtures (else pick
  other decks). 4. Fixtures in `conftest.py` that return the paths/text.
- **Done:** the fixtures are committed, a test checks the PDF text holds no name, GEM ID or pronouns, and every
  fixture card resolves in `CardDatabase`.
- **Status:** Done (2026-11-13). Fixtures in `tests/fixtures/fabrary/` (`deck1.txt`, `deck2.txt`, `deck1.pdf`,
  `deck1_split.json`; `.gitattributes` marks them `-text`). Only the footer id differs from the owner's exports
  (placeholder id). The PDF is the owner's blanked export, unchanged: metadata is only Producer (jsPDF) and
  CreationDate, no XMP. `deck1_split.json` is `{"cards": [{"name", "pitch" (0 = none), "main", "side"}]}` sorted
  by name then pitch, 33 cards, main 70 + side 10 = 80; no hero (the API's `deckCards` doesn't list it; the hero
  is in `deck1.txt`) and no tokens. `tests/importers/conftest.py` fixtures: `fabrary_dir`, `deck1_text_path`,
  `deck1_text`, `deck1_pdf_path`, `deck2_text_path`, `deck2_text`, `deck1_split_path`,
  `deck1_split_counts` (function-scoped `(main, side)` tuple of `Counter[CardKey]`, the T18 answer key).
  `tests/importers/test_fabrary_fixtures.py` holds a thin `parse_cards` helper over T16's parser.
  All fixture cards resolve in pinned v8.2.0. `pdfplumber` added as a core dependency (T17).

### T16: Fabrary text export parser

- **Files:** `pkg/importers/fabrary/text.py`, `tests/importers/test_fabrary_text.py`
- **Steps:** 1. Parse the format in `docs/fabrary.md`: `Name:`/`Hero:`/`Format:` headers, `Arena cards` and `Deck
  cards` sections, `<n>x Name (red|yellow|blue)` lines (no color = white, pitchless), the footer link. Tolerate
  unknown sections and blank lines; cards are classified later by card data, not section. 2. `parse_deck_link(
  text_or_url) -> deck_id` (26-char ULID from `fabrary.net/decks/<id>`). 3. Errors name the line number: unparsable
  lines, a missing color on a card that has pitched versions (ambiguous), unknown format. 4. Return a pydantic
  `FabraryTextExport(name, hero, format, deck_link | None, cards: counts by CardKey)`.
- **Done:** `test_parse_deck1_export`, `test_bad_line_reported`, `test_white_and_ambiguous_lines` and
  `test_parse_deck_link` pass.
- **Status:** Done (2026-11-13). Module `fab_sideboard_companion.importers.fabrary.text` (not `pkg/`):
  `parse_text_export(text) -> FabraryTextExport`, `parse_deck_link(text_or_url) -> str` (upper-case 26-char ULID),
  `check_cards(export, database) -> None` (also checks the hero via `hero_line`; case or spelling
  mismatches say "did you mean"), `FabraryTextError(ValueError)` (`.errors: tuple[str, ...]`, one per
  problem, each starting `line N:` where it has a line; all collected, sorted by line), `PITCH_WORDS` (add
  `"purple": Pitch.PURPLE` there if an export ever uses one; added in T17: the text export writes
  `1x Soul of Existence (purple)`, see `soul_of_existence.txt`), `FORMAT_NAMES` ("classic constructed", "silver age",
  also "cc"/"sage", case-insensitive). `FabraryTextExport` (frozen, strict): `name`, `hero: str` (name as written,
  resolve via the database), `format`, `deck_link: str | None`, `lines: tuple[CardLine, ...]`, `warnings`, and the
  property `cards -> Mapping[CardKey, int]` (read-only `MappingProxyType`, a new view per call, so bind it once;
  T18 wraps in `Counter`). `CardLine(key, count, line, section)`. Decisions: the parser is pure; the ambiguity
  step is `check_cards` (unknown names with `suggest()` hints; a no-color line whose card only exists pitched is
  reported as ambiguous; a color the card lacks lists its versions), and T18/T19 must call it (it is not run by
  the parser). Duplicate name+pitch lines are merged (counts summed, first line/section kept) and reported in
  `warnings`, not an error. A heading is any line after a blank/header line and directly before a card line, but not one
  starting with a digit or ending in (red|yellow|blue) (error: a mistyped card line); a heading other than
  "Arena cards"/"Deck cards" adds a warning. Other unparsable lines are errors. A bare name without
  `Nx` is an error. A malformed link line is an error; no link is `deck_link=None` (~~T19 raises
  `MissingDeckLink`~~ superseded 2026-11-13: the link is optional, see T19).

### T17: Fabrary PDF export parser

- **Files:** `pkg/importers/fabrary/pdf.py`, `tests/importers/test_fabrary_pdf.py`
- **Steps:** 1. Extract text with a PDF library (pdfplumber suggested: it can split the two matchup columns by x
  position; add it as a core dependency with `uv add`). 2. Page 1: hero, equipment table and pitch columns (the
  merged decklist, used as a cross-check against the text export); never keep the name, GEM ID or pronouns.
  3. Pages 2+: matchup blocks per `docs/fabrary.md`: name, turn order (`Go first` / `Go second` / `No
  preference`), `N cards in deck`, `+Nx` / `-Nx` lines (color `(Red)` etc. optional), note text (wrapped lines
  joined). 4. Pydantic `FabraryPdfExport(hero, cards, matchups: tuple[FabraryMatchup, ...])`; errors name page and
  line.
- **Done:** `test_parse_deck1_pdf` (syrupy snapshot of all 22 matchups), `test_note_wrapping` and
  `test_pdf_decklist_matches_text_export` pass.
- **Status:** Done (2026-11-13). Module `fab_sideboard_companion.importers.fabrary.pdf` (not `pkg/`):
  `parse_pdf_export(source: Path | bytes | BinaryIO) -> FabraryPdfExport` = `parse_pdf_pages(read_pdf_pages(source))`
  (`read_pdf_pages` -> `tuple[PdfPage(width, words: tuple[PdfWord(text, x0, x1, top, size)])]`; parsing is pure and
  tested on synthetic words). `FabraryPdfError(ValueError)`, `.errors` each start with `page N:`, `page N, line M:` (sheet)
  or `page N, left|right column, line M:` (matchup lines counted per column), sorted by place; non-PDF bytes give
  "not a PDF file, or a damaged one". `FabraryPdfExport(hero: str, lines: tuple[PdfCardLine, ...], matchups:
  tuple[FabraryMatchup, ...], warnings)`: self-contained (could serve as the only decklist source later), no
  personal fields, and the PDF has no deck link, deck name or format. `PdfCardLine(name, count, column:
  SheetColumn, page, line)`; `SheetColumn` = `EQUIPMENT` (pitchless), `WHITE_OR_RED` (the "Pitch 0 / Pitch 1 (Red)"
  column: pitchless or red, T18 resolves it with card data), `YELLOW`, `BLUE`; `SheetColumn.pitches` gives the
  candidate pitches. Lines are in sheet order (row by row); a name twice in one column is merged with a warning.
  `FabraryMatchup(name, turn_order: PdfTurnOrder, deck_size: int, changes: tuple[MatchupChange, ...], note: str)`,
  in PDF order (blocks side by side: left, then right; = Fabrary's name order). `PdfTurnOrder` FIRST/SECOND/
  NO_PREFERENCE (values are the PDF texts), `.preference -> TurnOrder | None` for T51. `MatchupChange(key:
  CardKey, count >= 1, action: ChangeAction ADD/REMOVE)`, `.delta` signed; no color = `Pitch.WHITE`. Notes: lines
  stripped and joined by single spaces, `""` when none; typographic quotes kept. Cross-check (owner decision 3):
  `compare_decklists(pdf, text) -> DecklistComparison(pdf_hero, text_hero, differences: tuple[DecklistDifference(
  name, pitches, pdf_count, text_count), ...])`, `.matches`, `.messages()`; white and red of a name (and equipment)
  are compared together; it never raises. **Open for T18/T19:** the mismatch policy (likely fail and ask to
  re-export both; decided 2026-11-13: the import stops and asks for new exports, T19). Page 1 checks: title
  "DECK REGISTRATION SHEET", hero row (text before the "Event" label), "Weapon / Equipment" table, the three
  pitch headings, every column total, the equipment total and "Total cards"; any unrecognised text below the
  personal header is an error. Nothing above the equipment table except
  the hero is read or quoted (personal fields). Cells split by x gaps and assigned to the column whose heading
  centre is nearest; a cell without a count continues the name above it in that column (wrapped names: assumed,
  not seen in a real export). Matchup pages: page 2 must carry the "Matchup configurations" heading (a PDF with
  only page 1 has no matchups); columns split at half the page width; a name line is recognised by its larger
  font (14 pt vs 10 pt body), several in a row are one wrapped name; it must be followed by a turn order and an
  `N cards in deck` line (else an error). Change lines run until the first other line; after that everything is
  note. A line starting `+Nx`/`-Nx` that doesn't parse (or N < 1) is an error. Lines at the top of a column on a
  later page continue the last block of that column (assumed layout, not seen in Deck 1). `split_color` in
  `text.py` is now public (shared color parsing). `test_matchup_adds_agree_with_split` confirms Deck 1's max adds
  equal `deck1_split.json`'s side counts. Layout uncertainty: ~~a decklist overflowing page 1 (no "Total cards" on
  page 1) is an error~~ (handled since round 3); ~~where purple (pitch 4) cards and Demi-Heroes are listed is unknown~~ (both seen, see below).
  Review round 1: fixture `sage.pdf` (Silver Age Fai, 2 pages, 4 matchups, size 40; conftest `sage_pdf_path`)
  shows a 19-row column fits on page 1 and the totals move down; page overflow (well over ~30 rows), purple
  cards and Demi-Heroes are still unseen. A matchup without changes prints `Cards unchanged` (dropped; a change
  line right after it is an error). ~~The hero is read only from the last header row~~ (round 3: the first row), whose "Hero" label lines up
  with "Full Name" (a wrapped personal value can't become the hero). Name detection uses the size of the turn
  order / size lines as the body size. Only pdfplumber's `PdfminerException` is caught (it wraps pdfminer's
  errors). `test_matchup_sizes_give_one_default` (slow, pinned card DB): size - added + removed deck cards is
  63 for every Deck 1 matchup and 40 for every Silver Age one. **For T18/T51:** a note whose first line starts
  with `+Nx`/`-Nx` is read as a change line (ambiguous text); when a change line names an unknown card, say it may
  be the start of a note.
  Review round 3: the sheet may continue on later pages (fixture `cindra_overflow.pdf` / `.txt`, CC Cindra,
  Dracai of Retribution, 80 cards, 3 pages; conftest `cindra_pdf_path`, `cindra_text`): page 2 continues the red
  column without headings (cells go to page 1's column centres), then the totals and "Total cards"; the yellow
  column is empty but its heading and `0 Total Pitch 2` still print. The sheet ends on the page with "Total
  cards" (or before the first page with the "Matchup configurations" heading); matchups start on the next page,
  which must carry the heading. `PdfCardLine.page` added; sheet errors name their page. Its 5 matchups (sizes 51,
  62, 60, 59, 53, one `Cards unchanged`) all give default size 51 in the size test. The hero row is now the
  first header row whose "Hero" label lines up with "Full Name" (a wrapped Event value below it is fine; wrapped
  personal values start further right). A hero name that wraps onto a second line is an error by design (no
  Hero field found intact is safer than guessing). ~~Still unseen: where purple cards and Demi-Heroes are listed.~~ (Both seen since.)
  Post-approval: a count-less cell continues a name only when it starts where that column's names start (within
  3 pt of the first entry's name x on the sheet), so a page number or a header on a continuation page is a
  "cannot parse" error, not part of a name. Sheet text on a page with the "Matchup configurations" heading gives
  "page N: the decklist ends on the matchup page (unknown layout); export the deck as PDF from Fabrary again"
  and no matchups are read. Fixture `levia.pdf` (Deck 2's public Levia deck, 1 page, no matchups, 80 cards;
  conftest `levia_pdf_path`) shows the **Demi-Hero in the equipment table, printed "Front / Back" and cut short**:
  `1 Levia, Redeemed / Blasmophet, Lev...`. ~~(Superseded below: " /" splitting and the visible-start name.)~~
  Truncation seems to depend on the character count, not the width: the Levia line is 33 visible characters +
  "..." (about 138 pt) while "Convulsions from the Bellows of Hell" (36 characters, about 137 pt, blue column of
  the same width) is complete; so far likely "names over 36 characters become 33 + '...'", from one sample.
  Addendum (review of 3a07f49 + owner decision on purple): `split_sheet_name(printed) -> (name, truncated)`
  (public) splits only on " / " (one slash, spaces around): the front face, complete, `truncated=False`. Real
  single cards named "X // Y" (11 in the pinned data, e.g. "Arcane Seeds // Life") are kept whole (slow test runs
  every pinned name through it). Otherwise `name` is the **printed text, dots included**, and `truncated=True`
  when it ends in "..." or "\u2026", meaning "may be cut": real names end in "..." too ("And Again...", "To Be
  Continued..."). `compare_decklists` tries the exact name first, then the one text name starting with the name
  without the dots (same pitch bucket); otherwise it reports the printed name. **For T18:** resolve a `truncated`
  line by exact name first, then by a unique prefix (dots removed) against card data; error when the prefix
  matches nothing or several cards. Two cut names with the same visible start in one column would merge with only
  a warning; not seen (Fabrary first shrinks the font to 9 pt, and the only cut seen is the Demi-Hero back face).
  **Purple:** fixture `soul_of_existence.pdf` (a Levia deck, 1 page, no matchups, 80 cards; conftest
  `soul_pdf_path`) lists the pitch-4 card "Soul of Existence" in the "Pitch 3 (Blue)" column. Owner decision: a
  special case via the explicit table `PURPLE_CARD_NAMES` in `pdf.py`: a blue-column entry named there gets
  `SheetColumn.PURPLE` (`pitches == (Pitch.PURPLE,)`), and a matchup change line naming it with "(Blue)" or no
  colour gets `Pitch.PURPLE`; "(Purple)" is accepted too (T16's `PITCH_WORDS` now has `"purple"`). The set isn't
  in the pinned card data yet, so there is no card-DB or size test for it. The "purple unseen" item is closed.
  Its text export (`soul_of_existence.txt`, placeholder link; conftest `soul_text`) writes
  `1x Soul of Existence (purple)` while the PDF puts the card in the blue column; `compare_decklists` finds no
  differences. Tests never run `check_cards` on it (the card isn't in the pinned data).
  **For T18:** Soul of Existence isn't in the pinned card data v8.2.0 (upstream PR #553). Owner decision: a card
  missing from the card data fails the import with a clear message; test that failure with the `soul_of_existence`
  fixtures (`soul_pdf_path`, `soul_text`).

### T18: Fabrary export to DeckList (split inference)

- **Files:** `pkg/importers/fabrary/deck.py`, `tests/importers/test_fabrary_deck.py`
- **Steps:** Input: T19's parsed exports (a text export, a PDF export, or both; owner decisions 2026-11-13, spec
  "Deck import & sync"; with both, T19 has already checked that their decklists agree) and, for a text sync, the
  target deck's `previous` split (T26 picks the target first). 1. Resolve each card through `CardDatabase`. A card
  missing from the pinned data (e.g. set "Usurp the Shadow Throne", incl. Soul of Existence, upstream PR #553)
  fails with a clear message naming it; no vault-provisional fallback. PDF sheet lines: a
  `SheetColumn.WHITE_OR_RED` entry takes the one version, pitchless or red, that exists and is not a token; when
  every such version is a token, the token (routing drops it with a warning; owner decision 2026-11-13); if
  none or still several remain, it is an error (v8.2.0 example: Hyper Driver exists pitchless, a token, and red,
  so it resolves to red). A `truncated` name matches the exact name first (real names end in "..." too, e.g. "And
  Again..."), then a unique prefix (dots removed), else an error (no match or several). An unknown card in a
  matchup change line may be the start of a note (notes may start with `+Nx`): say so in the error. 2. Deck facts:
  hero from either export; format and name from the text export; PDF only: the name defaults to the hero's name
  and the format is inferred from the hero's `Card.legality`, ignoring bans (a SAGE-banned hero still maps to
  SAGE). A hero legal in neither format (e.g. a Living Legend) or, defensively, in both fails the import with a
  message naming the hero and suggesting the text export. `deck_link` only from a text export (else `None`, never
  asked for). 3. Infer main vs side from the PDF matchups as in `docs/fabrary.md` (side = max adds; sizes
  cross-check; a gap means unused sideboard deck cards, reported for the user). Without a PDF everything is main,
  or, with a `previous` split (text sync), it carries over and only new/changed keys are reported (added copies
  to main; removed copies leave the sideboard first, then main; owner decision 2026-11-13). With a PDF the
  split is always inferred again and `previous` is not used (a PDF sync proposes it as staged changes, T26); its
  matchups serve only the split inference here (T51 imports matchups, never on a sync). 4. Route
  to zones by card data: main/side deck cards, default loadout/side equipment, Demi-Heroes (never sideboard); drop
  tokens and back faces. 5. The default loadout is not derived here: the caller
  derives it with T13's `derive_default` and the deck's stored choice (review round 1).
  6. Return `ImportedDeck(decklist, name, format, deck_link | None, split_notes, warnings)` (`warnings` carries the
  exports' `warnings`, e.g. T16's merged duplicate lines); the main deck is not size-checked.
  Note (2026-11-12): `DeckList` keeps the imported split (main equipment stays in `default_loadout`); spare copies
  and loadout leftovers are `DerivedLoadout.spares`, not moved to `side_equipment`.
- **Done:** `test_deck1_split_matches_api` (against `deck1_split.json`), `test_no_pdf_all_main`,
  `test_pdf_only_deck` (Deck 1 PDF alone: same DeckList as with the text, format CC, name = hero),
  `test_pdf_only_hero_format` (a SAGE-banned hero maps to SAGE; a hero legal in neither fails naming the hero),
  `test_white_or_red_resolved` (deck1/levia sheets), `test_white_or_red_rule_covers_pinned_names` (slow, pinned
  data: every name with a non-token pitchless or red version resolves to exactly one, 2,256 names in v8.2.0;
  token-only names, 40 such as Agility, Ash, Runechant and Gold, resolve to the token: 2,296 in all), `test_truncated_name_resolution`
  (synthetic `PdfCardLine`s: unique prefix, no match, several matches, and the exact name winning for a real
  name like "And Again..."; levia has no truncated line since `split_sheet_name`), `test_unknown_card_fails`
  (`soul_pdf_path` and `soul_text`: the message names Soul of Existence), `test_export_warnings_carried`,
  `test_unused_sideboard_gap_reported`, `test_previous_split_carries_over` and `test_deck_from_exports` (syrupy
  snapshot of the DeckList) pass.
- **Status:** Done (2026-11-13). Module `fab_sideboard_companion.importers.fabrary.deck`:
  `deck_from_exports(database, *, text=None, pdf=None, previous: DeckList | None = None) -> ImportedDeck`
  (T19's `build_deck` wraps it; `previous` is the target deck's last approved `DeckList`, used only without a
  PDF). `ImportedDeck(decklist, name, format, deck_link, split_notes:
  tuple[SplitNote, ...], warnings)` (frozen dataclass). No loadout field (review round 1, PM): T19/T26 call
  `derive_default(decklist.default_loadout, db, decklist.hero, choice)` themselves with the deck's stored choice
  (`NeedsChoice` is a result, not an error; Deck 1 and Levia give `NeedsChoice`). `SplitNote(kind: SplitNoteKind, message, key: CardKey | None, count)`, kinds
  `UNUSED_SIDEBOARD` (the gap, `count` = k), `SIZE_MISMATCH` (see below), `NEW_CARD` and `COUNT_CHANGED` (text
  sync). Errors: `FabraryDeckError(ValueError)` with `.errors` (all collected per phase: hero, PDF-only format and
  decklist together, then matchups), each starting `line N:` (text), `page N, line M:` (sheet), `page 1:` / `line N:` + hero, or
  `matchup 'X':`; T19 turns them into `ImportFailed`. Public helpers: `resolve_sheet_line(line, db) -> CardKey`
  (exact name via `by_name`, then for `truncated` lines the one prefix match among names with a version fitting
  the column, **never back faces** (else "Teklo..." would also match Teklovossen); the column bounds the pitch;
  white-or-red takes the one non-token version, else the one token (owner decision 2026-11-13; routing drops it
  with a warning); errors suggest the text export), `hero_format(hero) -> Format`,
  `FORMAT_TITLES`. **Decisions:** with both exports the text decklist is used (exact keys) and the PDF only for
  the matchups; the hero comes from the text export when given (its line number in errors). A text export's
  format wins (no hero-legality check). Unknown cards (text or sheet) say "not in the pinned card data"; the
  Soul of Existence fixtures fail on 12 unknown cards (the whole "Usurp the Shadow Throne" set), Soul of
  Existence among them. Matchup change lines are checked before inference: an unknown card, a card not in the
  decklist, adds above the decklist count or cuts above the inferred main count are errors with the "may be the
  start of a note" hint (none can happen in a consistent export); a change on a non-sideboardable card
  (Demi-Hero, token) is an error without it. Side = max adds per matchup (adds and cuts summed per key within a
  matchup). Size cross-check (deck cards only): one default size equal to the inferred main count: no note; one
  default below it: `UNUSED_SIDEBOARD` with k; anything else (sizes disagree, or a default above main):
  `SIZE_MISMATCH` note listing each matchup's default, not an error (owner confirmed 2026-11-13). A PDF without
  matchups (Levia, Soul) gives everything in main and no notes. Text sync carry-over (owner decision 2026-11-13): side = max(0, previous sideboard copies - removed
  copies), so added copies go to main and removed copies leave the sideboard first, then main (2 main + 1
  side, now 2 copies: 2 main); keys not in the
  previous decklist are `NEW_CARD` (main), changed totals `COUNT_CHANGED`; non-sideboardable keys (Demi-Heroes)
  get no note; cut keys are left to T25's diff. Routing: Demi-Heroes -> `demi_heroes` (all copies), equipment
  and weapons -> `default_loadout`/`side_equipment`, deck cards -> `main`/`side_cards`; tokens, back faces, hero
  cards and non-deck entries are dropped with a warning (`"1x Agility dropped: a token"`; back faces: "a back face (only front faces count)"); note messages
  say "1 copy" / "N copies" after the exports'
  warnings (text first, then PDF). Tests: `tests/importers/test_fabrary_deck.py` (fast ones on the sample DB with
  synthetic `FabraryPdfExport`s and `copy_card`/`with_cards` for extra cards; every test on the pinned DB is
  slow, via the new session fixture `pinned_card_db` in `tests/importers/conftest.py`). Names: the Done list's
  `test_white_or_red_resolved` and `test_no_pdf_all_main` are split into a fast synthetic test and a slow
  fixture test (`test_no_pdf_all_main_deck1`); `test_pdf_only_hero_format` is parametrized plus
  `test_pdf_only_hero_legal_in_neither_fails` / `..._in_both_fails`. Counts in v8.2.0: 2,256 names resolve to a
  non-token, 40 token-only names to the token (2,296 in all); a name that is only a back face (Nitro Mechanoid)
  resolves to it and routing drops it. Round 1 also added `test_routing_through_split_inference` (Evo
  deck equipment, Polly Cranka, a quiver, a synthetic purple card), `test_token_only_name_resolves_to_the_token`
  and `test_hero_format_error_reported_with_card_errors`. For T26: a PDF sync passes `previous=None` and gets no carry-over notes; diff the result against the
  approved DeckList. For T51: matchup changes are validated here only for split inference; T51 maps them again.

### T19: Import facade

- **Files:** `pkg/importers/__init__.py`, `tests/importers/test_facade.py`
- **Steps:** One import box (owner decision 2026-11-13), in two steps so the sync target can be picked in
  between: **parse → pick target (T26) → build.** 1. `parse_exports(text=None, pdf=None) -> ParsedExports` takes a
  text export, a PDF export, or both (at least one), plus a small content check the UI uses to tell a pasted or
  dropped input apart (a PDF starts with `%PDF-`; anything else is read as text). It runs T16/T17's parsers, calls
  T16's `check_cards(export, database)` on a text export (its line-numbered errors go into `ImportFailed`) and,
  with both exports, T17's `compare_decklists`: if they differ, the import stops with `ImportFailed` listing
  `.messages()` and asking for new exports of both. `ParsedExports` carries the exports, the hero and the deck
  link (`None` without a text export; there is no `MissingDeckLink`). 2. `build_deck(parsed, previous_split=None)
  -> ImportedDeck` runs T18; the caller passes the target deck's last approved split only for a text-only sync
  (a new deck or a sync with a PDF passes `None`). 3. Every parse failure, unknown card or T18 error becomes
  `ImportFailed(reason)` with a message that says what to re-export or fix.
- **Done:** `test_import_failed_message`, `test_text_only_pdf_only_and_both`, `test_mismatched_exports_stop` and
  `test_check_cards_runs` pass.
- **Status:** Done (2026-11-13). Package `fab_sideboard_companion.importers` (`__init__.py`, everything in one
  file). `parse_exports(database, text: str | bytes | None = None, pdf: bytes | Path | None = None) ->
  ParsedExports` (the plan's signature plus a leading `database`, needed by `check_cards`); `parse_inputs(database,
  *inputs)` for the one import box (sorts one or two inputs by `input_kind`, any order; two of a kind or a pasted
  `%PDF-` string fail); `input_kind(data: str | bytes) -> InputKind` (`PDF` when it starts with `%PDF-`, else
  `TEXT`); `ParsedExports(text, pdf, hero, deck_link)` (frozen dataclass; parsed exports only, no page-1 data);
  `build_deck(database, parsed, previous: DeckList | None = None) -> ImportedDeck` (deviations: takes `database`;
  T18's name `previous` kept, a `DeckList`, not a bare split; passed on only when `parsed.pdf is None`, a PDF
  always re-infers). Errors: `ImportFailedError(ValueError)` with alias `ImportFailed` (N818 wants the suffix, as
  with `UnknownCard`); `.reason` (= `str(error)`: "The text export can't be imported:", one `- ` line per problem,
  then what to re-export) and `.problems` (the underlying messages with their `line N:`, `page N, line M:` or
  `matchup 'X':` locations, hero/count lines for a mismatch). Text bytes are decoded as UTF-8 (BOM ok), else
  cp1252. A PDF in the text slot, non-PDF bytes in the PDF slot, a missing file and a damaged PDF are
  `ImportFailed`; nothing is stored beyond the parsed exports. Tests: `tests/importers/test_facade.py` (fast ones
  on the sample DB; PDF and fixture tests are slow on `pinned_card_db`). For T21/T26/T27: a PDF-only import has
  `deck_link=None` and the hero as the name; T26 calls `parse_exports`/`parse_inputs`, picks the target, then
  `build_deck(db, parsed, previous)` with the target's last approved `DeckList`; T27 shows `ImportFailed.reason`
  and may list `.problems`. Review round 1: **parse validates fully**: after the parsers, `check_cards` and the
  comparison, `parse_exports` runs a dry `deck_from_exports` (no `previous`), so unknown sheet cards, hero-format
  failures and matchup-line errors fail at parse, before T26's target pick; `build_deck` can then fail only on
  `previous`-related problems. Errors of both exports are reported in one `ImportFailed`. `build_deck` does not
  derive the default loadout: T26 calls `derive_default` with the deck's stored choice. Input handling: `input_kind`
  finds `%PDF-` in the first 1024 bytes after BOM/whitespace; empty or whitespace-only inputs are skipped by
  `parse_inputs`, and an empty `text` fails ("The text export is empty"); UTF-16 text (BOM) is decoded, text with
  NUL fails; a `str` PDF fails; the unreadable-file message omits the path. `read_pdf_pages` maps pdfplumber's
  malformed-PDF errors (bad MediaBox, ...) to `FabraryPdfError`. No Living Legend PDF fixture exists, so that parse
  failure is covered only by T18's hero-format tests.

### T20: (merged into T19)

- **Status:** Removed (2026-11-12): the old T19 text parser became T16 and the facade moved to T19 when the API
  client was dropped.

### T21: Store tables: Deck, DeckVersion

- **Files:** `pkg/store/models.py`, `tests/store/test_models.py`
- **Steps:** 1. SQLModel tables `Deck` (own `id` primary key: the deck's identity; `fabrary_link` nullable,
  unique when set; name, format, hero, turn_order_default, default_loadout_choice, card_db_version) and
  `DeckVersion` + `DeckVersionCard` (zone, key, count, imported_at). 2. An in-memory SQLite fixture.
- **Done:** `test_roundtrip_deck_version` and `test_fabrary_link_optional_unique` (two decks without a link are
  fine; two with the same link are not) pass.
- **Status:** Done (2026-11-13). `store/models.py` (no relationships, plain FKs; table names are SQLModel's defaults).
  `SQLModel.metadata.naming_convention` is set at the top of the module (ix/uq/ck/fk/pk; uq and ck are
  `<kind>_<table>_<given name>`), so all constraints have stable names for T23: `pk_deck`, `uq_deck_fabrary_link`,
  `ck_deck_format`, `ck_deck_turn_order_default`, `ck_deck_hero_pitch`, `fk_deckversion_deck_id_deck`,
  `fk_deckversioncard_version_id_deckversion`, `uq_deckversioncard_key`, `ck_deckversioncard_zone/count/pitch`.
  `Deck` (`deck`): `id` PK, `fabrary_link` str|None (SQLite lets many NULLs through), `name`, `format` (`Format`,
  VARCHAR+CHECK), `hero_name` + `hero_pitch` (int 0-4; `hero_key` property gives the `CardKey`),
  `turn_order_default` (`TurnOrder`, NOT NULL, **default SECOND**, owner decision 2026-11-13),
  `default_loadout_choice` (JSON, NULL = no choice, else `[[name, pitch, count], ...]`; `encode_choice` /
  `decode_choice` convert to/from T13's `Counter[CardKey]`; **in-place edits of the list are not persisted, always
  assign a fresh `encode_choice(...)`**), `card_db_version` str. `DeckVersion` (`deckversion`): `id`, `deck_id` FK
  (ON DELETE CASCADE, indexed), `imported_at` (`UtcDateTime`, default now UTC, naive rejected). `DeckVersionCard`
  (`deckversioncard`): `id`, `version_id` FK (cascade; no own index, the unique key leads with it), `zone`
  (`DeckZone` = DeckList's five zone names: `main`, `default_loadout`, `side_cards`, `side_equipment`,
  `demi_heroes`), `name`, `pitch` int, `count`; unique (`version_id`, `zone`, `name`, `pitch`), `count > 0`,
  `pitch BETWEEN 0 AND 4`. Helpers: `version_cards(decklist) -> list[DeckVersionCard]` (set `version_id` before
  adding) and `decklist_from_rows(hero, rows, db) -> DeckList`. **Versions store cards only** (owner decision
  2026-11-13): hero, name and format live on `Deck`; a hero or format change found on sync is part of T26's staged
  review and is applied to `Deck` when the user confirms. Fixtures: `tests/store/conftest.py` (`engine`, `session`,
  in-memory, foreign keys on, `Deck.metadata.create_all`, not migrations).
  The naming convention lives on the shared `SQLModel.metadata` in `store/models.py` (chosen over a `store/base.py`),
  so later table modules (T48, ...) must import `store.models` before defining tables.
  For T22/T23: import `store.models` so `SQLModel.metadata` is filled; the engine sets `PRAGMA foreign_keys=ON` on
  connect; decide explicitly whether the Alembic env does too (batch table copies and cascades depend on it).
  Alembic autogenerate does not compare CHECK constraints: changing an enum's values needs a hand-written batch
  migration that drops and recreates the named CHECK (a test compares each enum CHECK with its enum).
  For T24/T26/M5: the newest version (by `id`, not `imported_at`) is the last approved state in M1-M4, because only
  confirm_sync writes versions; M5's persisted "review pending" state will need a status column or staging storage;
  after a card-DB update only the latest version needs rebuilding. **Link ordering (T26):** SQLite checks UNIQUE
  per statement and the unit of work updates in PK order, so deck X (lower id) taking deck Y's link in one commit
  fails with `IntegrityError`; clear the other holder, `session.flush()`, then set the link, all in one transaction
  (`test_link_swap_needs_the_other_holder_cleared_first`).

### T22: DB session + Alembic wiring

- **Files:** `pkg/store/db.py`, `pkg/store/migrations/env.py`, `script.py.mako`, `alembic.ini` (verify
  `script_location`)
- **Steps:** 1. `get_engine(path)` with the default path under the user data dir. 2. Point env.py `target_metadata` at
  `SQLModel.metadata`. 3. Enable `render_as_batch=True` for SQLite.
- **Done:** `uv run alembic current` runs without error.
- **Status:** Done (2026-11-13). `store/db.py`: `get_engine(path=None)` (creates the folder; `PRAGMA foreign_keys=ON`
  on every connect), `get_session(engine=None) -> Session` (use as a context manager), `resolve_db_path(path=None)`
  (argument > env var `FAB_SIDEBOARD_DB` > `default_db_path()` = `platformdirs.user_data_dir("fab-sideboard-companion",
  appauthor=False)/library.db`), `alembic_config(path)`, `head_revision()`, `current_revision(path)`,
  `upgrade_database(path=None) -> Path | None`. **Upgrade/backup:** a missing file is created at head with no backup;
  an existing file whose revision differs from head is first copied (sqlite3 backup API) to
  `<name>.<UTC %Y%m%dT%H%M%S%fZ>.bak` next to it (the path is returned), then `alembic upgrade head` runs; a file at
  head is untouched (None). **T27 must call `upgrade_database()` at app start** (not done here). `env.py` takes the DB
  from `config.attributes["db_path"]` (set by `alembic_config`) or the same default/env logic for the CLI; online only.
  **PRAGMA decision:** migrations use `get_migration_engine` (driver autocommit + explicit `BEGIN`, so all migrations
  of a run are ONE real transaction: env.py also sets `transactional_ddl=True` and does not call `begin_transaction()`, else Alembic commits per migration; pysqlite alone commits each DDL statement) with `foreign_keys=OFF` set on connect
  (a no-op inside a transaction), so batch table copies cannot cascade-delete children; `PRAGMA foreign_key_check`
  runs before the commit and a violation rolls everything back (RuntimeError). **Failure (owner decision 2026-11-13):**
  if the upgrade raises, the backup is restored over the file with the sqlite3 backup API (engines disposed first; if the restore itself fails the error says so and still names the backup) and `DatabaseUpgradeError`
  (`.backup` = the file) is raised, naming the backup; a failed creation of a new file deletes it. The app must not
  start then. A DB at a revision this app does not know raises `DatabaseTooNewError` before any backup. A backup name
  that exists gets a `-N` suffix. `get_engine` caches one engine per path (`dispose_engines()` for tests and restore);
  **T27 should hold the engine via `st.cache_resource`**, and call `upgrade_database()` before the first query, showing
  `DatabaseUpgradeError`/`DatabaseTooNewError` messages. **T24:** `get_session` uses `expire_on_commit=True`, so the repo
  returns domain objects (or reads fields before closing). `tests/conftest.py` has an autouse fixture setting
  `FAB_SIDEBOARD_DB` to a tmp file and disposing engines. `env.py` raises on `sqlalchemy.url` and `-x` arguments.
  `render_item` in env.py renders `AutoString` as
  `sa.String(length)` and `UtcDateTime` as `sa.DateTime()`, so revisions import neither sqlmodel nor the app. `script.py.mako`
  output (verified with a throwaway autogenerate) is lint and pyrefly clean except import order, which the repo's fix
  hook sorts: run the ruff fix on a new revision. Its docstring is `Migration <id>.` then the
  message. Added `versions/__init__.py` (INP001), the `platformdirs` dependency and `tests/store/test_db.py`.
  **T23 must add:** the `0001` revision (autogenerate with `FAB_SIDEBOARD_DB` at a temp file, review by hand; enum
  CHECK constraints are not compared by autogenerate); `test_upgrade_downgrade`; `test_no_pending_autogen_diff`; and the upgrade
  tests that need a real older revision: a DB at an older revision gets a `.bak` holding the pre-upgrade data and
  then reaches head, a failed real migration rolls back and restores the backup (fake-revision versions of these
  exist in `test_db.py`), and child rows survive a batch migration.
  Today's tests use a copied migrations dir with fake revisions (`fake_migrations` fixture) or patched functions.
  T23 added the 5-newest backup retention (see T23 Status); `test_migrations.py` has the real-revision tests.

### T23: Initial migration + migration test

- **Files:** `pkg/store/migrations/versions/0001_initial.py`, `tests/store/test_migrations.py`
- **Steps:** 1. Autogenerate the migration and review it by hand. 2. Test upgrade to head then downgrade to base on a
  temp file. 3. Test that the head schema equals the metadata (alembic `compare_metadata` is empty).
- **Done:** `test_upgrade_downgrade` and `test_no_pending_autogen_diff` pass. The second test also protects every later
  migration.
- **Status:** Done (2026-11-13). `versions/0001_initial.py` (revision `0001`, autogenerated against a scratch DB, hand-checked): tables `deck`,
  `deckversion` (+ index `ix_deckversion_deck_id`), `deckversioncard`; all named pk/uq/ck/fk constraints, the five enum and
  pitch/count check constraints (autogenerate did emit them via `sa.Enum(create_constraint=True)`, names come from the naming convention
  through the target metadata), FK `ON DELETE CASCADE`, no server defaults (defaults are Python-side); downgrade drops everything.
  The ini `file_template` prefixes a date: rename the generated file to `000N_<slug>.py` (revision id stays `000N`).
  **Adding a migration:** change `store/models.py`, autogenerate with `FAB_SIDEBOARD_DB` at a scratch file and
  `--rev-id 000N`, rename, review by hand (CHECK changes need a hand-written batch migration: drop and recreate the named
  CHECK; use `recreate="always"` if needed), run ruff. `tests/store/test_migrations.py` guards: `test_upgrade_downgrade`,
  `test_no_pending_autogen_diff` (type and server default compare), check constraints at head equal the models' (autogenerate does not compare them on existing tables),
  head schema equals `create_all` (columns, pk, fk, unique, checks, indexes), new file created at head, head DB byte-identical,
  unversioned DB without app tables backed up, then upgraded; the throwaway-revision tests are described under
  "Review round 1 fixes" below.
  **Backup retention (owner decision 2026-11-13):** after a SUCCESSFUL upgrade that made a backup, `db._prune_backups` keeps
  the 5 newest `<db>.<stamp>[-N].bak` (`KEEP_BACKUPS`), ordered by stamp then suffix; never after a failure, never other files.
  Skipped: a real downgrade-with-data test (0001 downgrade only drops tables).
  **Review round 1 fixes (2026-11-13):** `test_migrations.py` is not pinned to `0001`: it compares with
  `db.head_revision()`, its throwaway revision is `zz_test` (down_revision = the real head when written), and test
  data is inserted at `0001` then upgraded through every real revision (verified with a throwaway real `0002` +
  model field in a scratch copy: all pass; the old file failed most). Schema comparison sorts columns by name. The
  enum CHECK names in `0001` are frozen as `op.f("ck_deck_format")`, `op.f("ck_deck_turn_order_default")`,
  `op.f("ck_deckversioncard_zone")` (a test runs 0001 under a changed naming convention); later migrations must do
  the same. **Unversioned files (owner decision 2026-11-13, "detect and refuse"):** a file with no
  `alembic_version` row but any of the app's tables (the narrower check: tables in `SQLModel.metadata`; unrelated
  tables or an empty file still upgrade normally) raises `UnversionedDatabaseError(DatabaseUpgradeError)` naming the
  file and the tables (tables or views, names matched case-insensitively); no backup, nothing changed, never
  stamped. T27 catches it as a `DatabaseUpgradeError` (`.backup` is None). Upgrade-failure messages now hold only the
  error type and first line (`error.orig` for a `DBAPIError` when it is not None); the full error is chained (`__cause__`). Pruning: `_prune_backups(db_path, newest, keep)` never
  deletes the new backup (keeps it plus the 4 newest others, so a clock that ran ahead can't remove it), is best
  effort (an `OSError` per file is logged via `logging` and skipped; it never raises after a successful upgrade).
  The test modules no longer `delenv` `FAB_SIDEBOARD_DB` in autouse fixtures (conftest's isolation stays on).

### T24: Deck repository

- **Files:** `pkg/store/repo.py`, `tests/store/test_repo.py`
- **Steps:** `create_deck`, `get_deck(deck_id)`, `list_decks()`, `find_deck_by_link(link) -> Deck | None`,
  `add_version(deck, decklist)`, `latest_version(deck) -> DeckList`.
- **Done:** `test_deck_reloads_last_state` and `test_find_deck_by_link` pass.
- **Status:** Done (2026-11-13). `store/repo.py` (tests `tests/store/test_repo.py`). **Session contract:** every
  function takes the `Session` first and **never commits**; the caller owns the transaction
  (`with get_session() as s: ...; s.commit()`), so T26's confirm_sync can move a link, set the hero, add a version
  and update the deck in one commit. Writers flush (ids are set on return); a failed flush needs
  `session.rollback()`, after which the session is usable again. A `deck` argument must be loaded in the SAME
  session (`object_session(deck) is session`), else `ValueError` before any change: **keep deck ids across
  sessions and Streamlit reruns (T27), never `Deck` rows**, and reload with `get_deck`. Returned `Deck`s are ORM
  rows: read fields before the session closes or commits (`expire_on_commit=True`).
  API: `create_deck(session, *, name, deck_format, decklist, card_db_version) -> Deck` (hero from `decklist.hero`;
  always adds the first version, so a deck made here never lacks one; turn order default SECOND and no loadout
  choice: set them on the returned deck; a blank `card_db_version` raises `ValueError`. `CardDatabase` does not
  carry its version, so T26 must pass the version string of the db it built the decklist with). It takes no link:
  `set_link` applies the link rule and returns the deck it took the link from, for T26's review note; both calls
  run in one caller-owned transaction. `get_deck(session, deck_id) -> Deck` (raises
  `DeckNotFoundError(LookupError)`); `list_decks(session) -> list[Deck]`, sorted in Python ignoring accents and
  case (owner decision 2026-11-13: NFKD, combining marks dropped, casefold), then by name, then id;
  `find_deck_by_link(session, link: str) -> Deck | None`; `set_link(session, deck, link | None) -> Deck | None`
  (DB mechanics of the link rule only: clears the link from any other holder, flushes, sets it on `deck`,
  replacing its own, flushes; returns the deck it was taken from, None if none or `deck` already held it, compared
  by id; `None` clears `deck`'s own link; the deck must be flushed). Links must be canonical deck ids,
  `domain.deck_id.is_deck_id` (26 upper-case Crockford base32, what `parse_deck_link` returns; also used by the
  importer), else `ValueError` in `set_link` and `find_deck_by_link`. Which deck takes the link, and when, stays
  T26's. `set_hero(session, deck, hero: CardKey)` for a confirmed hero change (flushed deck; always follow it
  with `add_version` in the same transaction: the hero key is checked only there).
  `add_version(session, deck, decklist) -> DeckVersion` (deck must be flushed and have `decklist.hero`, else
  `ValueError`; format is not checked, `DeckList` has none); `latest_version(session, deck, card_db) -> DeckList`
  (highest version id; needs a `CardDatabase` to rebuild and validate; raises `NoDeckVersionError(LookupError)` for
  a deck without versions, and `DeckListError`/`UnknownCardError` if a stored card no longer fits `card_db`).
  Originally no `delete_deck`; T26b added it. T26: `previous` for `build_deck` =
  `latest_version(session, deck, card_db)`; a new deck = `create_deck` then `set_link`.

### T25: Decklist diff (interim sync)

- **Files:** `pkg/changes/diff.py`, `tests/changes/test_diff.py`
- **Steps:** 1. `diff(old, new) -> DecklistDiff` covering added, cut, moved main↔side (including partial moves), and
  count changes. 2. `human_summary()`.
- **Done:** `test_partial_move_detected` (3 main becomes 2 main + 1 side) and `test_add_cut_count` pass.
- **Status:** Done (2026-11-13). `changes/diff.py` (tests `tests/changes/test_diff.py`, sample DB only, fast).
  `diff(old: DeckList, new: DeckList) -> DecklistDiff` (no card data needed; deterministic). **Data** (frozen
  dataclasses, no slots, tuples only; the record is just the fields, everything else is derived properties):
  `DecklistDiff(hero_changed: tuple[CardKey, CardKey] | None, changes: tuple[CardChange, ...])`, `changes`
  sorted by key (name, then pitch; white before red), one per key whose count changed in any zone; `CardChange(key, zones: tuple[ZoneCount, ...])` holds every
  zone the key is in in either version (unchanged zones too, so totals add up), in `DeckZone` order;
  `ZoneCount(zone: DeckZone, before, after)` (`.delta`); `Move(key, source, target, count)`. **Every
  `__post_init__` validates** (review round 1), so M5 rows rebuilt into these fail loudly: `ZoneCount` needs a
  `DeckZone` (`TypeError`) and counts >= 0; `CardChange` needs a tuple (`TypeError`) of at least one zone,
  strictly in `DeckZone` order (no repeats), no zone with 0 before and after, and at least one nonzero delta;
  `Move` needs count >= 1 and a `ZONE_PAIRS` pair either way round; `DecklistDiff` needs a tuple of `changes`
  (else `TypeError`) sorted by key, each key once, and a `hero_changed` of two different heroes; every other
  violation raises `ValueError`. **Semantics (PM decisions 2026-11-13):** per `CardKey`;
  `is_added` (old total 0), `is_cut` (new total 0), `is_count_changed` (both > 0, totals differ); `moves` within
  `ZONE_PAIRS` = `main`<->`side_cards` and `default_loadout`<->`side_equipment` (A to B: min(decrease in A,
  increase in B)); `demi_heroes` has no partner. `residual`: `(zone, delta)` per zone not explained by moves
  (sums to the total change); a count change shows there which zone gained/lost (2 main -> 2 main + 1 side:
  count 2->3, residual +1 side_cards, no move; 3 main -> 1 main + 1 side: move 1 plus count 3->2, residual -1
  main). A key that changes zones outside a pair (card-data reclassification, e.g. `main` -> `default_loadout`)
  is never a move: same total is `is_rezoned` (residual only), another total is a count change with both zones in
  its residual. Added/cut keys never move. `DecklistDiff` views: `is_empty`, `added`, `cut`, `count_changed`,
  `moves` (by key, then pair order), `rezoned`. **`human_summary() -> tuple[str, ...]`**: `()` when empty (the UI
  shows its own "No changes"); one line per item, grouped hero, added, cut, moved, count changes, other zone
  changes; zone names from `ZONE_LABELS` ("main", "main-deck equipment", "sideboard", "sideboard equipment",
  "Demi-Heroes"; owner decision 2026-11-13: `default_loadout` holds Fabrary's main-deck equipment, spares
  included, so "default loadout" wording is reserved for reports of what `derive_default` changes); keys via `str(CardKey)` ("Name (red)", white bare); "1 copy"/"N copies". Lines:
  `Hero changed from A to B`; `K: added, 2 copies in main` / `K: added, 3 copies: 2 in main, 1 in sideboard`;
  `K: cut, 2 copies from main` (same split form with "from"); `K: 1 copy moved from main to sideboard`;
  `K: 2 copies, was 3; -1 in main` (residual deltas signed, comma-joined); `K: 2 copies, zones changed: -2 in
  main, +2 in main-deck equipment`. Grouping by kind stays (PM, review round 1): M5's causes are per kind
  (move: Preserve, count: Follow). A key with a move and a count change gets both lines. **Moved `DeckZone`** from
  `store/models.py` to `domain/decklist.py` (store imports it; values unchanged, no migration) so the engine
  diff needs no store import. For T26: `stage_sync` returns `diff(latest_version(...), imported.decklist)`; the
  hero change is `hero_changed`. **Boundary with T18's split notes (review round 1):** the sync review shows the
  diff and drops T18's `NEW_CARD`/`COUNT_CHANGED` notes (the diff reports the same facts); only
  `UNUSED_SIDEBOARD`/`SIZE_MISMATCH` (PDF split inference) are shown beside it. T18's code is unchanged.
  **Reclassification:** `latest_version` raises `DeckListError` when a stored card no longer fits the current card
  data, so the `rezoned`/cross-pair paths are reachable only when the old version is rebuilt with its old card
  data; T26/M5 must not assume `rezoned` shows up on its own after a card-DB update. For M5: record `changes`
  (key, zone, before, after rows) plus `hero_changed`; moves/residuals are derived. Tests include a hypothesis
  property test of the move/residual arithmetic (`test_card_change_arithmetic`, 500 derandomized examples).

### T26: Sync service (M1–M4 behaviour)

- **Files:** `pkg/changes/sync.py`, `tests/changes/test_sync.py`
- **Steps:** Order: T19 `parse_exports` → this task's target pick → T19 `build_deck` → stage. 1.
  `pick_target(parsed, open_deck) -> Deck | DeckChoice` (owner decisions 2026-11-13, spec "Forked or copied
  decks"). No question only when unambiguous: a deck is open and the export has no link (e.g. a PDF), or its link
  is the open deck's, or the open deck has no link and no other deck holds it: the open deck; no deck open and a
  saved deck holds the link: that deck. Otherwise the user chooses (`DeckChoice`): no deck open and no deck holds
  the link (or no link): "new deck" or "update deck X" (any saved deck; with no saved decks it is simply a new
  deck); a deck open but the link belongs to another saved deck: "update <open deck>", "update <linked deck>" or
  "new deck"; a deck open with a different link and no deck holding the export's (a fork): "update <open deck>"
  or "new deck". 2. `stage_sync(deck, parsed)` calls `build_deck` with the deck's last approved split for a
  text-only export (it carries over) or `None` with a PDF (the split is re-inferred; the moves show up in the diff
  as proposed changes the user confirms; the PDF's matchups are not imported) and returns the diff (T25) without
  saving. The review shows the diff (`human_summary`) and drops T18's `NEW_CARD`/`COUNT_CHANGED` split notes,
  which repeat it; only `UNUSED_SIDEBOARD`/`SIZE_MISMATCH` notes (PDF inference) are shown beside it. So
  `stage_sync` returns a small staged-sync result (name left to T26) holding the diff, those kept split notes
  and `ImportedDeck.warnings`, for T27 to show. 3. `confirm_sync` creates a new
  DeckVersion. Link rule (also for a new deck): a deck updated or created from an export with a link takes that
  link, replacing its own; any other deck holding it has it cleared, with a note in the review, and keeps
  everything else.
- **Done:** `test_nothing_saved_until_confirm`, `test_pdf_sync_proposes_split`, `test_sync_target` (each
  unambiguous case; no deck open and no match; open deck vs linked deck; open deck with a different link and no
  deck holding the export's: a fork) and `test_link_rule` (updating X moves the link from Y; a new deck takes the
  link from Y; a moved link replaces X's own link) pass.
- **Status:** Done (2026-11-13). `changes/sync.py`, tests `tests/changes/test_sync.py` (sample DB wrapped with a
  version; one slow deck1 text-then-PDF test). Gotchas: `changes/CLAUDE.md`. **Flow (T27):** `parse_inputs` →
  `pick_target(session, parsed, open_deck_id)` (target rules replaced by T26b) → if a `DeckChoice`, show `.message` and each option's `.label`, keep
  the chosen `option.target` → `stage_sync(session, db, parsed, target)` → review → `confirm_sync(session, db,
  staged, decklist=None, loadout_choice=None)` → `session.commit()` (rollback on any error). Review: `deck_changes()`,
  `diff.human_summary()`, `split_notes`, `warnings`, a loadout picker when `staged.loadout` is a `NeedsChoice`
  (re-run `derive_default(corrected.default_loadout, db, hero, staged.kept_choice)` after a correction that moves
  equipment); `staged.is_empty` = show "No changes" (still show split notes and
  warnings). **Keep across reruns:** `ParsedExports`, `DeckChoice` / chosen
  `SyncTarget`, `StagedSync` (plain data, deck ids); never `Deck` rows. **Drop** the stage after confirm (a second
  confirm is stale or a harmless no-op). **Errors to catch:** `ImportFailed` (parse, and the build inside `stage_sync`); `SyncError`,
  with subclass `StaleSyncError` = re-pick or re-stage (missing open/target deck; at confirm: deck deleted or
  changed, link holder moved, newer deck for a new-deck stage, another card data version). Plain `SyncError`: deck
  without a version or no longer fitting the card data (stage); bad correction, empty/illegal loadout choice, or
  none where one is needed (confirm). **Deviation:** `pick_target` returns `SyncTarget(deck_id | None)`, not a
  `Deck` (a new deck has no row; ids survive reruns). **Decisions:** owner (2026-11-13): a PDF-only sync never
  changes name or format, even with another hero (a new PDF-only deck gets the hero's name and inferred format); an
  unchanged final decklist adds no version (`SyncResult.version_added` False, `version_id` the existing one) while
  deck facts, link, choice and `card_db_version` still apply; a hero change clears the stored loadout choice (staged
  without it; confirm stores the given choice or None). PM: stale stage = `DeckState` (version id, name, format,
  hero, link, loadout choice, `card_db_version`) + the export link's holder + the newest deck id for a new deck +
  `db.version`; a split correction keeps hero and per-key totals of main + side cards, main + side equipment and
  Demi-Heroes; a loadout choice must be non-empty and make `derive_default` equip exactly it, and a `NeedsChoice`
  without a choice is refused; `card_db_version` = new read-only `CardDatabase.version` (set by `load`). Author: a
  new deck's diff is against an empty decklist of its hero (every card "added" with its zones); the NO_MATCH /
  NO_LINK reasons split by whether the export has a link. **Support changes:** repo `latest_version_id`,
  `newest_deck_id`, `update_deck`, `set_loadout_choice`; `engine`/`session`/`pinned_card_db` fixtures moved to
  `tests/conftest.py`. **For M5:** syncs update `Deck.card_db_version`, so M5 must not use it as its
  "card-DB review pending" marker (see T83).

### T26b: Import target, PDF split mode, deck deletion

- **Files:** `pkg/changes/sync.py`, `pkg/store/models.py`, `pkg/store/repo.py`,
  `pkg/store/migrations/versions/0002_deck_split_mode.py`, `pkg/importers/__init__.py`,
  `pkg/importers/fabrary/deck.py`, `pkg/domain/enums.py`; tests `tests/changes/test_sync.py`,
  `tests/store/test_repo.py`, `tests/store/test_models.py`, `tests/store/test_migrations.py`,
  `tests/importers/test_facade.py`, `tests/importers/test_fabrary_deck.py`, `tests/domain/test_enums.py`
- **Steps:** Owner decisions 2026-11-13 (T27 mockup review; spec "Import target (forked or copied decks)").
  1. **Import target:** one entry point (the sidebar's "Import or sync a deck"); the open deck never decides. A
  saved deck holding the export's link is synced without a question (with another hero: see 2); otherwise the
  user picks "new deck" or a saved deck with the same hero (and the same format when the export states one: a
  text export; a PDF alone lists every deck with the hero); with no such deck only "new deck"; nothing saved: a
  new deck, no question. The open deck may only be preselected in the dropdown. The link rule is unchanged; a
  dropdown deck with another link gets a review warning that its link changes. 2. **No hero swaps on sync:** a link match whose deck has another
  hero is not synced: the message names that deck and both heroes, and the only option is "import as a new deck"
  (it takes the link; the old deck loses it, noted, and keeps everything else); the dropdown never lists
  other-hero decks; T26's engine support stays, hidden ("Future"). 3. **Per-deck PDF split mode:** INFER
  (default, T26's behaviour) or KEEP (keep the last approved split like a text sync); `stage_sync` uses the
  deck's mode, a new deck always infers; `StagedSync` records it; repo setter. 4. **Deck deletion:**
  `delete_deck` cascading to versions; AUTOINCREMENT deck ids; revisit the new-deck stale check. Migration 0002.
- **Done:** `test_sync_target` (rewritten), `test_open_deck_only_preselects`,
  `test_link_match_with_another_hero_asks_for_a_new_deck`, `test_link_swap_warning_on_a_dropdown_deck`,
  `test_pdf_split_mode_keep`, `test_new_deck_always_infers`, `test_stale_when_the_split_mode_changed`,
  `test_new_deck_stage_stale_after_a_deck_came_and_went`, `test_delete_deck_cascades`,
  `test_deck_ids_are_never_reused`, `test_decks_at_0001_upgrade_to_head`, `test_downgrade_to_0001_keeps_the_decks`,
  and from review round 1 `test_deleted_deck_ids_stay_used_through_later_migrations`,
  `test_stage_refuses_another_hero` and `test_pdf_without_matchups_has_its_own_label` pass.
- **Status:** Done (2026-11-13). **Target API:** `pick_target(session, parsed, open_deck_id=None) -> SyncTarget |
  DeckChoice`. `DeckChoice(reason, options, preselected: SyncTarget | None = None)`: `options[0]` is "new deck"
  (`OptionKind.NEW`, `NEW_DECK`), then the `OptionKind.SAVED` options (`.deck_options`: the dropdown, in
  `list_decks` order, maybe empty); `preselected` is the open deck when it is one of them (validated), else None;
  `.message` by `ChoiceReason` NO_MATCH / NO_LINK / LINK_OTHER_HERO (T26's OPEN, LINKED, LINK_ELSEWHERE and FORK
  are gone). `TargetOption(kind, target, deck_name, deck_format)`, `.label` "New deck" / "Name (Classic
  Constructed)". An
  unknown `open_deck_id` is ignored (no `StaleSyncError` any more). Heroes are compared by `CardKey`:
  `ParsedExports` gains `hero_key` (from parse's dry build) and the property `stated_format` (the text export's,
  None for a PDF alone). **Other hero (owner decision 2026-11-13):** `pick_target` never raises. A link match
  whose deck has another hero returns `DeckChoice(ChoiceReason.LINK_OTHER_HERO, (new deck,),
  hero_mismatch=HeroMismatch(deck: DeckRef, deck_hero, hero))`; its `.message` ("The export's Fabrary link belongs
  to X, a A deck, but the export's hero is B. A sync can't change a deck's hero: import it as a new deck. The new
  deck takes the link; X keeps everything else.") renders like any choice, whose only option is the "Import as a
  new deck" button; confirming moves the link (link rule, `LinkChange.note`). `DeckChoice` validates that
  `hero_mismatch` is set exactly for that reason, with only "new deck". **Link swap warning:**
  `StagedSync.link_warning` = "This deck's Fabrary link will change from <old> to <new>" when the synced existing
  deck already has another link (`LinkChange.replaces`), else None; T27 shows it as a visible WARNING (the plain
  line stays in `deck_changes()`). **Split mode:** `PdfSplitMode` (`domain/enums.py`: INFER "infer", KEEP
  "keep"); `Deck.pdf_split_mode` NOT NULL, default INFER;
  `set_pdf_split_mode(session, deck, mode)` (session guard, flush). `build_deck(db, parsed, previous, *,
  keep_split=False)` / `deck_from_exports(..., keep_split=False)`: with a PDF, `keep_split` carries `previous`
  over (ValueError without `previous`); parse still validates fully (its dry build has no `previous`, and the
  matchup lines are checked either way). `StagedSync.split_mode: PdfSplitMode | None` (None = no PDF) and
  `.split_label` ("Split: inferred from Fabrary's matchups" / "Split: the PDF has no matchups, everything in
  main" (INFER with a matchup-less PDF, `StagedSync.pdf_has_matchups` False) / "Split: kept from your saved
  split" / "Split: everything in main (a text export doesn't mark sideboard cards)"); `DeckState.pdf_split_mode`
  makes a mode change between stage and confirm stale, only for a stage with a PDF (a text-only stage ignores
  it). **Owner decision (2026-11-13):** with KEEP the matchups give no
  `UNUSED_SIDEBOARD`/`SIZE_MISMATCH` notes (they would judge a split the user chose to keep, on every sync); the
  carry-over notes are dropped as for a text sync. **Hero guard (review round 1, PM):** `stage_sync(..., *,
  allow_hero_change=False)` refuses an existing target with another hero (`SyncError`: "X is a A deck, but the
  export's hero is B. A sync can't change a deck's hero: import it as a new deck."), so a stale or wrong target
  can't stage a hero swap; T27 never passes True. **Delete:** `delete_deck(session, deck)` (session guard,
  flush; the DB's `ON DELETE CASCADE` removes versions and cards, and every later per-deck table must declare it;
  `ValueError` when the connection has foreign keys off). After a delete drop the open deck id, a staged sync of
  it (confirming it is stale: "no longer exists") and any `DeckChoice`. **Ids:** `deck.id` is AUTOINCREMENT;
  `newest_deck_id` reads `sqlite_sequence` (the highest id ever given), so a deck created and deleted between a
  new-deck stage and its confirm still makes that stage stale. That holds only while migrations keep the
  sequence (below). **Migration `0002`** (`0002_deck_split_mode.py`;
  autogenerate gave only the `add_column`, without the CHECK or AUTOINCREMENT, so hand-written): batch-recreates
  `deck` with `table_kwargs={"sqlite_autoincrement": True}` and `pdf_split_mode` (CHECK
  `op.f("ck_deck_pdf_split_mode")`, server default 'infer' for existing rows, dropped in a second recreate);
  downgrade drops the CHECK, the column and AUTOINCREMENT. `deck`'s PK is now inline and unnamed (no `pk_deck`).
  Gotchas (store/CLAUDE.md): every later batch recreate of `deck` must pass that `table_kwargs` (reflection
  drops AUTOINCREMENT; `_schema` in `test_migrations.py` compares it) AND save `sqlite_sequence` before and
  restore it after (the recreate reseeds it from max(id), so a deleted deck's id would come back; review round
  1). 0002 does so around its second recreate (`_saved_deck_seq`/`_restore_deck_seq`, copied into later
  revisions since they don't import the app); the `zz_test` template does too, and
  `test_deleted_deck_ids_stay_used_through_later_migrations` fails for a revision that forgets it. The engine
  keeps T26's hero-change support (`stage_sync(..., allow_hero_change=True)`/`confirm_sync`, `set_hero`,
  clearing the loadout choice) and its tests; `pick_target` never offers it.

### T27: Streamlit shell: import & deck view

- **Files:** `pkg/ui/app.py`, `pkg/ui/pages/deck.py`, `pkg/ui/services.py` (thin calls into the library)
- **Steps:** Owner decisions 2026-11-13 (mockup review; T26b). 1. **Sidebar:** a scrollable list of saved decks
  to open one, and the app's ONE entry point, "Import or sync a deck": paste the text export and/or drop the PDF
  export, or upload a `.txt` text export (told apart by content). Parse (T19), then pick the target (T26b:
  `pick_target(session, parsed, open_deck_id)`): a `DeckChoice` shows its `.message` and "New deck" or "Sync into
  an existing deck" with a dropdown of `deck_options` starting on `preselected`; a `LINK_OTHER_HERO` choice shows
  its message and only an "Import as a new deck" button. Then stage and review. No Sync button on the deck page
  and no "Close open deck" button. 2. **Deck page:** the decklist by zone and the deck flags, as information only (no
  acknowledging; that is T44, M2); the PDF split mode control (`set_pdf_split_mode`); "Delete deck" with a
  confirmation (`delete_deck`, then drop the open deck id and any stage). One confirm click deletes, but an
  accidental double-click must never get through: e.g. "Delete deck" opens a dialog whose confirm button sits at
  another position and is ignored for a short moment after the dialog opens (or until a fresh rerun). 3.
  **Review:** `split_label`, `link_warning` as a visible warning, the diff,
  the kept split notes and warnings, a split editor (move cards between main and sideboard: `confirm_sync(...,
  decklist=...)`), the loadout picker when `staged.loadout` is a `NeedsChoice`, and a confirm step. 4. The
  uploader caps PDFs at 2 MB (owner decision; the T19 reviewer measured a 20 MB garbage "PDF" taking 24 s to be
  rejected).
- **Done:** run `uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py`, import real exports (text,
  PDF, both), then re-sync. Checked by hand. **M1 complete.**
- **Status:** Done (2026-11-13), pending the owner's hands-on check (below). Built from the owner-approved
  clickable skeleton (branch `t27-skeleton`, which wins over the mockups); all demo scaffolding removed.
  **Layout (`pkg/ui/`):** `app.py` (entry), `services.py` (the only door to the library), `views.py` (pure view
  builders), `markup.py` (escaping, pitch dots), `icons.py` (SVG icons), `models.py` (view dataclasses), `state.py`
  (session keys), `flow.py` (import flow steps), `screens/` (drawing only; **named `screens/`, not the plan's
  `pages/`**: Streamlit turns a `pages/` folder into sidebar page links). Gotchas: `pkg/ui/CLAUDE.md`.
  **Services API:** startup `open_library() -> Path | None` (`upgrade_database()` once per DB path via
  `st.cache_resource`; blocks on `DatabaseUpgradeError`/`UnversionedDatabaseError`/`DatabaseTooNewError` with no
  sidebar; toast names the backup), `library() -> Library(engine, cards)` (engine and
  `CardDatabase.load(pinned_version())` cached; `CARD_DATA_ERRORS` block the app); settings `pitch_display()`,
  `set_pitch_display()`; decks `list_decks() -> list[DeckSummary]`, `deck_view(id) -> DeckView` (counts, flags =
  `validate_deck` + the default loadout's warnings, `None` for SAGE; `problem` when the last version no longer
  fits the card data), `deck_flags(...)`, `set_pdf_split_mode`, `delete_deck(id) -> name`; import
  `too_big`, `parse_inputs(text, dropped)`, `parsed_summary`, `pick_target`, `stage_sync`, `confirm_sync(staged,
  decklist=None, loadout_choice=None) -> Confirmed`; review `review_diff`, `is_unchanged`,
  `loadout_choice_needed(decklist, kept_choice) -> ChoiceNeeded | None`, `check_loadout_picks`, `deck_counts`,
  `count_line`, `split_rows`, `with_side_edits`, `describe_loadout`, `format_name`. Every call opens and closes
  its own session; writers commit. **Counts:** `views.deck_counts(decklist) -> (Decklist, Main Cards, Sideboard
  Cards)` `Metric`s with captions ("60 deck cards + 6 equipment"; "6 deck cards + 7 equipment cards + 1
  Demi-Hero", Demi-Heroes always on the sideboard side, part shown only when > 0; spares count in Main);
  `views.count_line` for the review and split editor. Display only. **Settings:** new table `appsetting` (`name`
  PK, `value`; `store/models.py` `AppSetting`), migration **`0003_app_settings.py`** (new table only, downgrade
  drops it), repo `get_pitch_display` (default/unknown value: `TEXT`) / `set_pitch_display`, enum
  `PitchDisplay` (TEXT, DOTS) in `domain/enums.py`. **Icons:** `ui/icons.py` `icon_for(card)` (weapon subtype =
  type words minus class/talent/`weapon`/`1h`/`2h`/`equipment`/`generic`/`token`; perched companion, quiver,
  off-hand, zone, Modular, else `unknown`), `slot_label(card)`; slow tests check every weapon subtype and every
  loadout card in the pinned data has an icon. Placeholder art. **Library helpers added:**
  `cards.database.pinned_version()` (reads `data/cards/VERSION`; conftest uses it) and
  `domain.loadout.choice_conflicts(choice, cards, hero)` (per slot group, for the picker's live check).
  **Session-state keys** (`ui/state.py`): `page`, `open_deck`, `parsed` (`ParsedExports`), `choice`
  (`DeckChoice`), `chosen_target`, `staged` (`StagedSync`), `side_edits`, error keys, `delete_opened_at`,
  `pitch_display` (read from the DB once per run), `toasted_backup`; `drop_flow()` clears the flow keys after
  confirm/cancel/new import/opening a deck/delete. **Decisions (author):** the loadout picker uses number
  inputs for hands/modular groups and for repeated copies, radios otherwise; each group must get a pick;
  `check_picks` merges picks with `fixed` and `derive_default` must equip exactly the choice. The startup also
  blocks on missing card data (own error screen). Text in HTML-rendered Markdown is HTML- then Markdown-escaped
  (`markup.plain`). **Coverage:** `ui/app.py` and `ui/screens/*` stay omitted; `services`, `views`, `markup`,
  `icons`, `models`, `state`, `flow` are measured (AppTest covers flow/state partly). Tests: `tests/ui/`
  (`test_services.py`, `test_views.py`, `test_markup.py`, `test_icons.py`, `test_app.py` AppTest smoke: empty
  DB, text import with loadout pick, re-sync "No changes", pitch setting saved, delete, text + PDF (uploader
  reader monkeypatched: AppTest can't drop files), import failure, link held by another hero, PDF-only choice
  with the open deck preselected, stale stage then "Stage again", DB-too-new / unversioned / missing card data
  screens), plus repo settings, migration 0003, `pinned_version`, `choice_conflicts` tests. **Left for the
  owner's hands-on check:** real exports (text, PDF, both) and re-syncs in a browser; the look of the icons
  (placeholders), pitch dots and look-alike alerts in light and dark themes; real file drops (2 MB message);
  the delete dialog's double-click guard; the split editor's live "your edit" tags. **M1 complete
  (2026-11-14):** the owner's hands-on check passed (after the fixes below) and CI is green on Ubuntu.
  **Review round 1 (2026-11-14):** loadout picker: every group offers "Leave empty" (owner decision; checkbox for
  number groups, "no weapon or off-hand" for hands), `views.check_picks(..., empty=...)`; an all-empty choice is a
  problem (the library refuses an empty choice). Headings "Decklist changes"/"Decklist" fixed. The split editor's
  clamp messages (`state.SPLIT_CLAMP`) are a flow key and cleared on stage. The backup toast shows once per
  process (`services.upgrade_notice`). The sidebar drops the flow when the open deck was deleted elsewhere (info
  flash, page kept). Colons that start a word get a word joiner in `plain`/`label` (no `:fire:`/`:material/..:`
  codes). The engine is no longer `st.cache_resource`d (`get_engine` already caches per path; handover's wish
  dropped on review). Fast AppTests on the sample cards (`sample_app`) cover the delete guard, captions, hidden
  checks, "your edit", the 2 MB message, pitch dots and a deck deleted elsewhere. A leaked `sqlite3` connection in
  `tests/store/test_db.py` (a `with sqlite3.connect()` doesn't close) was the ResourceWarning.
  **Approved in round 2 (2026-11-14), post-approval nits:** the word joiner goes only after a colon that opens a
  code (`:fire:`, `:material/...`, `:red[`), so paths, times and URLs copy out clean; the backup toast is taken
  only after a successful start (the card-data error screen names the backup); the "nothing equipped" message
  points at the Equipment tab and its filter; the delete-guard test is deterministic; the pyrefly `search-path`
  is gone and the sample export is the `text_export` fixture in `tests/ui/conftest.py` (relative imports between
  test modules don't resolve in pyrefly either).
  **Owner addition (2026-11-14): `--test-db`.** `uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py
  -- --test-db` runs on a new, empty database (Streamlit 1.67 passes the args after `--` as `sys.argv[1:]`).
  `ui/options.py` `parse_args` (only `--test-db`; anything else is a `UsageError` error screen);
  `services.db_path()` = `resolve_db_path(test file or None)`, so the test file beats `FAB_SIDEBOARD_DB` and the
  default through store's own precedence (no env var mutation). The file lives in a `fab-sideboard-test-db-*`
  temp folder made once per server process (module state + lock; shared by reruns and tabs), is created at head
  by `open_library()`, and the folder is deleted at exit (`atexit`; a killed process can leave it). A banner "Test
  database: emptied every time the app starts." with the escaped path shows on every page, error screens
  included. Tests: `tests/ui/test_options.py`, services (`db_path`, made once, env DB untouched, folder removal),
  AppTest (banner, file reused across reruns and sessions, real DB untouched, unknown argument screen, banner on
  the card-data error screen).
  **`--test-db` review round 1:** the state moved to `store/throwaway_db.py`, kept as a `SimpleNamespace` on `sys`
  so Streamlit's source watcher re-importing `ui/` (or all of the package, with `PYTHONPATH=src`) after a save
  keeps the same file (regression test re-imports the modules). Owner decision: a `--test-db` start removes
  leftover folders of killed runs, safely (direct temp children with the prefix, no symlinks/junctions, only
  the DB's files + `in-use.lock`, lock takeable, DB deleted first; failures logged). The exit cleanup is
  injectable (tests record it). An unwritable temp folder gives an error screen with the banner.
  **Approved in round 2; post-approval nits:** leftover folders younger than 60 s are kept and `database_file`
  retries a vanished/locked new folder (two starts at once), contents are checked again once locked, backup files
  (`db.BACKUP_SUFFIX`) count as the database's own, the re-import test restores the package attributes. Owner's
  `.idea` run configurations no longer put `src` on `PYTHONPATH` (the watcher would re-import `store.models`;
  gotcha in `ui/CLAUDE.md`).
  **Fix during the M1 hands-on check (2026-11-14): PDFs with pitch dots.** Fabrary's "pitch as dots" export draws
  a matchup line's pitch as filled vector circles after the name (no text), so change lines read as pitchless and
  failed ("unknown card: Breaking Point", the app shows the suggestion "(red)" as dots). The sheet is the same in
  both styles. `read_pdf_pages` now keeps `PdfPage.dots` (small filled round curves, `PdfDot` with fill colour)
  and `PdfPage.images`; a change line's pitch is its dot count (1-4), cross-checked with the known colours
  (`_DOT_COLOURS`; unknown colour: count decides); malformed dots, dots off change lines or on the sheet, and dots
  plus a colour word fail naming the line. Also found on the owner's second dot export (affects both styles): a
  name with letters outside the PDF font ("Riches of Trōpal-Dhani") is drawn as an image. The sheet keeps such an
  entry (`PdfCardLine.name_as_image`, name `""`, never merged); `resolve_sheet_line` takes the one non-ASCII,
  non-hero/token/back-face name fitting the column (pinned v8.2.0: equipment = Twelve Petal Kāṣāya; yellow is
  ambiguous with Tremor of íArathael, so the import asks for the text export); `compare_decklists` matches it to
  the one such text name not printed on the sheet (else `IMAGE_NAME`). An image on a change line is an error (not
  seen). Fixture `cindra_dots.pdf` (conftest `cindra_dots_pdf_path`): `cindra_overflow.pdf`'s redacted pages 1-2 +
  page 3 of the owner's dot export of the same deck (page 3 holds no personal data; joined with pypdfium2, Producer
  "PDFium"); it parses equal to `cindra_overflow.pdf`.
  Review round 1: the first dot must only start at or after the line's last word (Fabrary places dots from a kerned
  width estimate); the colour mismatch reads "2 dots (pitch 2, yellow) drawn in red"; image-name candidates must
  fit the column's kind too (equipment table: equipment/weapons/Demi-Heroes; pitch columns: deck cards), and the
  error names the column; `PdfCardLine.image_box` (x0, x1, top, bottom on `page`) is kept for a later fix. **On
  hold (owner):** the PDF-only image-name resolution can pick a wrong card when the real one is missing from the
  pinned data; OCR options are being researched first. **Owner decision:** with pitch dots on, messages (errors,
  warnings, deck checks, import problems, split notes, all alerts) keep "(red)"; dots only in card listings
  (decklist, review changes, loadout lines, split editor). `markup.message_md`/`bullets` take no dots setting,
  `common.alert` is the plain Streamlit alert (the look-alike box is gone), alert card lists use `names_text`.
  **Image names by OCR (owner decision 2026-11-14, closes the hold):** `tesserocr` is a core dependency (wheels
  bundle Tesseract 5.5; ~57 MB on Windows), `pillow` is now declared too (used directly). Model: tessdata_fast
  4.1.0 `eng.traineddata` committed in `data/ocr/` (`-text`) with `model.sha256` (the only copy of the hash,
  checked before every use), `LICENSE` (Apache-2.0) and `NOTICE`; `scripts/fetch_ocr_model.py` restores it.
  `importers/fabrary/name_images.py`: `read_image_names` (run by `parse_pdf_export`, not `parse_pdf_pages`) reads
  each `name_as_image` line's JPEG stream (else a 576 dpi render) into `PdfCardLine.image_text`, or sets
  `image_problem` (never raises). Candidates are names outside Windows-1252 (`printed_as_text`; é/í print as
  text) fitting the column's pitch and kind; the reading must equal exactly one after `normalize_name`, else the
  import fails naming page/column/line and asks for the text export. With a text export `compare_decklists`
  cross-checks the reading (unread: the one such text name). Fixtures `name_images.pdf` (the real Riches image
  + a rendered Kāṣāya) and `name_image_unknown.pdf` (made-up "Riches of Trōpal-Dhanu"); conftest
  `name_images_pdf_path`, `name_image_unknown_pdf_path`. The owner's `color_pitch_example.pdf` now resolves the
  image to Riches; its import still fails on Violent Gusto (not in pinned v8.2.0: a later card-data update).
  **Approved in round 2; post-approval nits:** tesserocr is imported lazily in `name_images._start_tesseract` (a
  broken install fails only an image-name import), `tesserocr>=2.13`, root `CLAUDE.md` HTTP line fixed.

---

## M2: Matchups

### T28: Inferred tags

- **Files:** `pkg/engine/tags.py`, `tests/engine/test_inferred_tags.py`
- **Steps:** `inferred_tags(card) -> set[str]`, with tags like `pitch:1` (`pitch:0` for white cards), `cost:0`,
  `type:attack`, `defense:3`, `kw:go-again`, `kw:arcane-barrier`, `class:...`, `talent:...`.
- **Done:** `test_inferred_tags_snapshot` (syrupy) over the fixture cards passes.

### T29: Tag rankings

- **Files:** `pkg/domain/tags.py`, `tests/domain/test_rankings.py`
- **Steps:** 1. `TagRanking(tag, order: list[CardKey])`. 2. `sync_members(current)` appends new cards at the bottom and
  drops removed ones. 3. `move(key, index)`.
- **Done:** `test_new_cards_join_bottom` and `test_reorder` pass.

### T30: Role tags, core lock, opponent tags

- **Files:** `pkg/domain/tags.py`, `tests/domain/test_deck_tags.py`
- **Steps:** 1. `DeckTags`: role tags per CardKey, a `core` set, and opponent-hero tags per hero, all per deck. 2.
  `tags_for(card)` returns inferred plus role tags.
- **Done:** `test_core_is_a_tag_with_ranking` and `test_opponent_tags_per_deck` pass.

### T31: Rule model

- **Files:** `pkg/domain/rules.py`, `tests/domain/test_rules.py`
- **Steps:** 1. `Condition(opponent_tags, classes_talents)`. 2. A `Scope` that is either General or Hero(name). 3.
  Action variants: `ConcreteSwap(outs, ins)`, `TagSwap(cut_tag, n_out, add_tag, n_in, concentrate)`,
  `AddCut(key, delta)`, `LoadoutChange(slot, item)`. 4. `Rule(id, scope, condition, actions, priority)`.
- **Done:** `test_rule_json_roundtrip` passes for every variant (used for storage).

### T32: Matchup model

- **Files:** `pkg/domain/matchup.py`, `tests/domain/test_matchup.py`
- **Steps:** Fields: hero, ordered hero rule ids, disabled rule ids, turn_order (optional), short_note, full_note,
  fat_deck, acknowledged fingerprints, and acknowledged stacking pairs.
- **Done:** `test_effective_turn_order_falls_back_to_deck_default` passes.

### T33: Configuration + default configuration

- **Files:** `pkg/engine/config.py`, `tests/engine/test_config.py`
- **Steps:** 1. `Configuration(match_deck: Counter, loadout: Loadout, flags)`. 2. `default_config(decklist)`. 3.
  `available_sideboard(config, decklist)`.
  Note (2026-11-12): sideboard equipment = `decklist.side_equipment` + `DerivedLoadout.spares` (spare copies, choice
  leftovers, spare modular items); `default_config` must pass `spares` on to `available_sideboard`.
- **Done:** `test_default_config_from_decklist` passes.

### T34: General rule matching

- **Files:** `pkg/engine/matching.py`, `tests/engine/test_matching.py`
- **Steps:** `applies(rule, hero, hero_tags, hero_card)` matches on opponent tags, class/talent, or both (AND).
- **Done:** `test_tag_class_and_combined_conditions` passes.

### T35: Protected set

- **Files:** `pkg/engine/protection.py`, `tests/engine/test_protection.py`
- **Steps:** 1. Collect `core` cards. 2. Add cards, zones and hand slots named by hero concrete rules or loadout
  changes. 3. From hero tag rules, protect cut-tag cards against general cuts only and add-tag cards against general
  adds only.
- **Done:** `test_protection_sides` passes.

### T36: Apply concrete swap and add/cut

- **Files:** `pkg/engine/actions.py`, `tests/engine/test_actions_concrete.py`
- **Steps:** 1. Check before applying: an out must be in the match deck, an in must be available in the sideboard. 2.
  Apply as far as possible and raise a "can't fully apply" error flag. 3. AddCut changes the size by exactly its delta.
- **Done:** `test_swap_partial_raises_error` and `test_addcut_delta` pass.

### T37: Tag cut picker

- **Files:** `pkg/engine/picking.py`, `tests/engine/test_pick_cut.py`
- **Steps:** 1. Walk the ranking and take one copy per card, cycling back to the top. 2. `concentrate` mode takes every
  copy of the top card first. 3. Skip protected cards. 4. Report a shortfall.
- **Done:** `test_minus2_slow_cuts_top_two`, `test_concentrate`, `test_cycle` and `test_skip_protected` pass.

### T38: Tag add picker

- **Files:** `pkg/engine/picking.py`, `tests/engine/test_pick_add.py`
- **Steps:** Walk the sideboard ranking and, for each card cut by the same rule, prefer a same-pitch card (white is an
  ordinary pitch value). Report a shortfall.
- **Done:** `test_pitch_preference` (including a white cut) and `test_shortfall_error` pass.

### T39: Loadout change action

- **Files:** `pkg/engine/actions.py`, `tests/engine/test_actions_loadout.py`
- **Steps:** Equipping a 2H weapon clears both hands; the item must be in the decklist.
- **Done:** `test_2h_replaces_both_hands` passes.

### T40: Resolver orchestration

- **Files:** `pkg/engine/resolve.py`, `tests/engine/test_resolve.py`
- **Steps:** 1. Follow the spec's steps 1 to 5. 2. A general action that hits a protected item is skipped with an info
  flag naming the rule. 3. A hero concrete cut of a core card is skipped with a warning; adding copies of a core card is
  allowed. 4. Respect per-matchup disabled rules. 5. Make the function pure and deterministic.
- **Done:** `test_resolution_order`, `test_general_skip_info_flag`, `test_core_cut_warning`,
  `test_disabled_rule_ignored` and `test_deterministic` pass.

### T41: Stacking detection

- **Files:** `pkg/engine/resolve.py`, `tests/engine/test_stacking.py`
- **Steps:** Raise a warning when two applied rules touch the same card or tag. The fingerprint is the pair of rule ids.
- **Done:** `test_stacking_warning_pair_fingerprint` passes.

### T42: Matchup validation

- **Files:** `pkg/engine/validate.py`, `tests/engine/test_validate_matchup.py`
- **Steps:** 1. Match-deck size: in CC, under 60 is an error and over 60 is a warning. 2. Copy limits. 3. No count above
  the decklist count. 4. Loadout (reuse T12). 5. Legality and bans.
  Note (2026-11-11): pass the deck hero to `validate`, and apply `empty_slot_flags(loadout, pool, db, hero)` to the
  matchup loadout with pool = decklist equipment (`default_loadout` + `side_equipment`). The sideboard equipment pool
  is `side_equipment` + the default loadout's `spares` (2026-11-12), so spares can be swapped in as well.
- **Done:** a parametrized `test_matchup_validation` passes.

### T43: Pitch curve check

- **Files:** `pkg/engine/pitch.py`, `tests/engine/test_pitch.py`
- **Steps:** Compute the pitch distribution before and after over all match-deck cards, with white deck cards as their
  own group, and warn when the shift passes a threshold (a constant for now, e.g. 10 percentage points
  in any group).
- **Done:** `test_pitch_shift_warning` passes.

### T44: Acknowledgments + fat deck

- **Files:** `pkg/engine/status.py`, `tests/engine/test_ack.py`
- **Steps:** 1. A warning is suppressed when its fingerprint is acknowledged and comes back when the condition
  changes. 2. Stacking acknowledgments are global per rule pair. 3. A fat-deck marker acknowledges the over-60 warning.
- **Done:** `test_ack_holds_until_condition_changes` and `test_stacking_pair_ack_global` pass.

### T45: Status computation

- **Files:** `pkg/engine/status.py`, `tests/engine/test_status.py`
- **Steps:** Ready, Needs attention or Archived (hero illegal). An unset turn order never causes Needs attention.
- **Done:** `test_status_table` passes.

### T46: Engine property tests

- **Files:** `tests/engine/test_properties.py` (`@pytest.mark.slow`)
- **Steps:** Use Hypothesis strategies for decks and rules. Invariants: fully applied tag swaps keep the size; concrete
  swaps and add/cut change the size by their stated counts; protected cards are never picked; the loadout never exceeds
  its slots.
- **Done:** `uv run pytest -m slow tests/engine/test_properties.py` passes.

### T47: Resolved-matchup snapshots

- **Files:** `tests/fixtures/decks/cc_sample.json`, `tests/engine/test_snapshots.py`
- **Steps:** Use a realistic fixture deck with about six rules across three heroes, and snapshot each resolved
  configuration with its flags.
- **Done:** the syrupy snapshots are committed and stable on a second run.

### T48: Store tables for tags, rules, matchups

- **Files:** `pkg/store/models.py`, `versions/0002_matchups.py`, `tests/store/test_matchup_store.py`
- **Steps:** Tables for role tags, core, rankings, opponent tags, rules (actions as JSON), matchups, matchup-rule order,
  disabled rules, and acknowledgments. Generate and review the migration.
- **Done:** `test_matchup_roundtrip` passes and `test_no_pending_autogen_diff` is still green.

### T49: Repository + resolve service

- **Files:** `pkg/store/repo.py`, `pkg/services.py`, `tests/test_services.py`
- **Steps:** `resolve_matchup(deck_id, hero)` and `resolve_all(deck_id)` load everything, call the engine, and return
  the results with their statuses.
- **Done:** `test_resolve_all_from_db` passes.

### T50: Not started list

- **Files:** `pkg/services.py`, `tests/test_not_started.py`
- **Steps:** List the heroes legal in the format that have no matchup.
- **Done:** `test_not_started_excludes_existing` passes.

### T51: Fabrary matchup import

- **Files:** `pkg/importers/fabrary/matchups.py`, `tests/importers/test_matchup_import.py`
- **Steps:** 1. Input: T17's `FabraryPdfExport` matchups. Turn each into concrete swap rules (deck-card +/- lines)
  plus loadout changes (equipment and weapon lines). A note may start with `+Nx` and then reads as a change line,
  so an unknown card in a change line may be the start of a note: say so in the error. 2. Map the matchup name to
  heroes (`docs/fabrary.md`): full hero name, else a moniker unique among format-legal heroes; anything else
  (class, archetype, custom, several heroes, or two matchups on one hero) goes into a `NeedsHeroChoice` list for
  the UI, where the user picks one or more heroes (same rules copied to each) or skips. 3. Notes go in the full
  note; turn order "Go first"/"Go second" is set, "No preference" stays unset; the short note stays empty; over
  60 cards marks the matchup fat deck.
- **Done:** `test_import_from_pdf_fixture` (Deck 1: "Aggro", "Fai and Cindra, Draconic", "Cindra First" and
  "Cindra 2nd" need a choice; check by hand which of the other 18 map directly against the pinned heroes), `test_turn_order_imported` and `test_fat_deck_marked` pass, and
  the imported matchups have status Needs attention.

### T52: Re-run import fills only missing heroes

- **Files:** same as T51
- **Steps:** Skip heroes that already have a matchup, and expose the import from deck settings.
- **Done:** `test_rerun_does_not_overwrite` passes.

### T53: UI: tags & rankings

- **Files:** `pkg/ui/pages/tags.py`
- **Steps:** Edit role tags and core, reorder rankings, and edit opponent-hero tags.
- **Done:** checked by hand: edits persist across a reload.

### T54: UI: general rules editor

- **Files:** `pkg/ui/pages/rules.py`
- **Steps:** Create, edit and reorder general rules for all four action types.
- **Done:** checked by hand: a new tag rule appears in the resolved matchups.

### T55: UI: matchup page

- **Files:** `pkg/ui/pages/matchup.py`
- **Steps:** Hero rules with priority; per-matchup rule toggles; turn order; short and full notes; fat-deck marker;
  resolved in/out list and loadout; flags with acknowledge buttons; status badge; Not started list with a create button.
- **Done:** checked by hand: a matchup can be taken from Needs attention to Ready.

### T56: UI: deck settings

- **Files:** `pkg/ui/pages/settings.py`
- **Steps:** Turn-order default, default-loadout choice when ambiguous, and the "import Fabrary matchups" button
  (upload the PDF export; resolve T51's `NeedsHeroChoice` list with a multi-hero picker or skip).
- **Done:** checked by hand. **M2 complete.**

---

## M3: PDF

### T57: Sheet view model

- **Files:** `pkg/pdf/model.py`, `tests/pdf/test_model.py`
- **Steps:** `MatchupSheet` contains the hero, turn order, ins and outs with counts, loadout line, short and full note,
  deck size (fat deck only) and a warning marker. Exclude Archived matchups and sort alphabetically.
- **Done:** `test_sheet_sorting_and_exclusion` passes.

### T58: PDF settings

- **Files:** `pkg/pdf/settings.py`, `tests/pdf/test_settings.py`
- **Steps:** Mode, base and minimum font size, columns, margins, page size (Letter or A4), visible fields, and page
  budget, with validation (minimum no larger than base).
- **Done:** `test_settings_validation` passes.

### T59: Per-page template

- **Files:** `pkg/pdf/templates/per_page.html.j2`, `pkg/pdf/templates/base.css`, `pkg/pdf/render.py`,
  `tests/pdf/test_html.py`
- **Steps:** `render_html(sheets, settings)` puts one matchup per page with a page break.
- **Done:** `test_per_page_html_snapshot` (syrupy) passes.

### T60: Compact template

- **Files:** `pkg/pdf/templates/compact.html.j2`, `tests/pdf/test_html.py`
- **Steps:** CSS columns with `break-inside: avoid` per matchup, using short notes.
- **Done:** `test_compact_html_snapshot` passes.

### T61: WeasyPrint rendering + page count

- **Files:** `pkg/pdf/render.py`, `tests/pdf/test_render.py` (slow)
- **Steps:** `render_pdf(html) -> (bytes, page_count)`.
- **Done:** `test_render_page_count`: per-page mode gives N pages for N matchups.

### T62: Shrink-to-fit

- **Files:** `pkg/pdf/fit.py`, `tests/pdf/test_fit.py` (slow)
- **Steps:** Step the font size down from base to minimum (or binary search) until the page count fits the budget.
- **Done:** `test_fits_budget_by_shrinking` passes.

### T63: Overflow report

- **Files:** `pkg/pdf/fit.py`, `tests/pdf/test_fit.py`
- **Steps:** When the deck still doesn't fit at the minimum size, return `Overflow(matchups=[...])`, using WeasyPrint
  layout boxes to find which matchups land past the budget. Text is never truncated.
- **Done:** `test_overflow_names_matchups` passes.

### T64: Sample render script

- **Files:** `scripts/render_samples.py`
- **Steps:** Render both modes from `tests/fixtures/decks/cc_sample.json` into `out/`.
- **Done:** the script produces two PDFs; check them by eye.

### T65: UI: PDF export

- **Files:** `pkg/ui/pages/pdf.py`
- **Steps:** Settings form, preview or download button, and the overflow message with links to the matchups.
- **Done:** checked by hand by printing a sheet. **M3 complete (first tournament use).**

---

## M4: Silver Age

### T66: SAGE format rules

- **Files:** `pkg/formats/rules.py`, `tests/formats/test_rules.py`
- **Steps:** Add SAGE: 55 maximum, exactly 40 in the match deck, 2 copies.
- **Done:** `test_sage_rules_values` passes.

### T67: Legality override file

- **Files:** `data/cards/overrides.toml`, `pkg/cards/overrides.py`, `tests/cards/test_overrides.py`
- **Steps:** Merge per-format legal, banned and season-sit-out hero entries over the database (shape it from T4's
  findings).
- **Done:** `test_override_wins` passes.

### T68: Format-parametrized validation

- **Files:** `tests/formats/test_validate_deck.py`, `tests/engine/test_validate_matchup.py`
- **Steps:** Parametrize the existing tests over CC and SAGE. In SAGE, a match deck that isn't exactly 40 is an error
  and there is no fat-deck path.
- **Done:** the parametrized tests pass for both formats.

### T69: Illegal-hero matchup flag

- **Files:** `pkg/engine/validate.py`, `tests/engine/test_illegal_hero.py`
- **Steps:** A matchup against a hero that is illegal in the format gets an error flag (archiving comes in M5).
- **Done:** `test_illegal_hero_flagged` passes.

### T70: UI format selection

- **Files:** `pkg/ui/pages/deck.py`
- **Steps:** Choose the format on import and pass it through to validation.
- **Done:** checked by hand by importing a SAGE deck. **M4 complete.**

---

## M5: Change handling

### T71: Change causes

- **Files:** `pkg/changes/causes.py`, `tests/changes/test_causes.py`
- **Steps:** Classify the old→new state into `Cause`s: Moved, Added/Cut/CountChanged (main), LoadoutChanged,
  SideboardOrRankingChanged, Errata, Banned/Illegal. Each cause can be applied on its own.
- **Done:** `test_classify_causes` passes.

### T72: Default choices table

- **Files:** `pkg/changes/causes.py`, `tests/changes/test_defaults.py`
- **Steps:** Map each cause to its default (Follow or Preserve, or Follow only for bans), as in the spec's table.
- **Done:** `test_defaults_match_spec` passes.

### T73: Dual resolution + affected matchups

- **Files:** `pkg/changes/review.py`, `tests/changes/test_affected.py`
- **Steps:** Resolve every matchup against the old and new states and keep those whose deck or loadout differs. A new
  sideboard card that changes nothing skips the review.
- **Done:** `test_only_changed_matchups_in_review` and `test_noop_addition_skips_review` pass.

### T74: Attribute changes to causes

- **Files:** `pkg/changes/review.py`, `tests/changes/test_attribution.py`
- **Steps:** Apply each cause separately to the old state to find which matchups it affects, with before and after.
- **Done:** `test_cause_matchup_mapping` passes.

### T75: Break detection

- **Files:** `pkg/changes/breaks.py`, `tests/changes/test_breaks.py`
- **Steps:** Find rules naming a cut card, swaps asking for more copies than exist, and banned cards. Preserve is not
  offered when the old result needs a cut or banned card.
- **Done:** `test_break_cases` and `test_preserve_not_offered_for_cut_card` pass.

### T76: Ranked fixes

- **Files:** `pkg/changes/fixes.py`, `tests/changes/test_fixes.py`
- **Steps:** Offer up to three fixes, ranked same tags, then same pitch (white included), then same
  type: replacement, clamp, tag fill, or drop the rule.
- **Done:** `test_fix_ranking` passes.

### T77: Preserve target

- **Files:** `pkg/changes/preserve.py`, `tests/changes/test_preserve_target.py`
- **Steps:** The target is the new state with the Preserved causes undone and the Followed causes kept.
- **Done:** `test_target_mixes_follow_and_preserve` passes.

### T78: Preserve freeze step (rules → concrete)

- **Files:** `pkg/changes/preserve.py`, `tests/changes/test_preserve_freeze.py`
- **Steps:** Switch off each rule whose result differs from the target and add concrete rules that reproduce it
  (tag-rule picks become concrete).
- **Done:** `test_tag_rule_frozen_to_picks` passes.

### T79: Preserve residual + loop

- **Files:** `pkg/changes/preserve.py`, `tests/changes/test_preserve_loop.py`
- **Steps:** Freeze any remaining difference as add/cut rules, then re-resolve and loop. Stop when the deck reaches the
  target, or put an error on the matchup when a pass switches nothing off.
- **Done:** `test_reaches_target` and `test_no_progress_errors` pass. Also add the Hypothesis property "Preserve reaches
  its target or raises an error" (slow).

### T80: Staged review state + change log storage

- **Files:** `pkg/store/models.py`, `versions/0003_changes.py`, `tests/store/test_review_store.py`
- **Steps:** Tables for the pending review (staged decklist or db version, per-cause choices), change-log entries, and
  the matchup archive flag.
- **Done:** `test_pending_review_roundtrip` passes, migrations stay green, and
  `test_matchups_use_last_approved_while_pending` passes.

### T81: Apply review

- **Files:** `pkg/changes/review.py`, `tests/changes/test_apply_review.py`
- **Steps:** Write a new DeckVersion (or db version), the freeze rules and the change-log entry, then clear the pending
  state. Replace the interim sync from T26.
- **Done:** `test_apply_writes_version_and_log` passes.

### T82: Card-db update check

- **Files:** `pkg/cards/update.py`, `tests/cards/test_update.py`
- **Steps:** Compare the pinned and new versions: new heroes, bans, legality changes, errata, and flagged rules across
  decks. The check is manual only.
- **Legality delta update (owner decision 2026-11-11):** T13a currently infers "banned" vs "not legal" for non-hero
  cards missing from a vault legal list. Replace that here: 1. a one-time full check fetches `card_id/` pages for every
  card off a legal list (~200 requests) and stores exact statuses; 2. each later update re-fetches only the legal
  lists (~15 requests) plus the all-cards listing (6), diffs against the last snapshot, and fetches pages only for
  cards that left a list or are new and unlisted; cards entering a list (e.g. LSS reprints at a lower rarity that
  become SAGE-legal) need no extra request; 3. an optional "re-verify banned cards" pass catches banned → not-legal
  label changes for cards that stay off the list. The vault has no change feed (`orderby=-updated_at` is ignored).
- **Done:** `test_update_summary` passes using two fixture versions.

### T83: Apply card-db update through review

- **Files:** `pkg/changes/review.py`, `tests/changes/test_db_update_review.py`
- **Steps:** Errata and bans become causes; the deck's `card_db_version` is set on apply. Syncs (T26) also
  set it, so it is not a "review pending" marker: track that separately.
- **Done:** `test_erratum_preserve_default` passes.

### T84: New-hero suggestion

- **Files:** `pkg/changes/heroes.py`, `tests/changes/test_new_heroes.py`
- **Steps:** Offer to create matchups for newly legal heroes in one click; skipped heroes stay in Not started.
- **Done:** `test_create_selected_new_heroes` passes.

### T85: Auto archive / restore

- **Files:** `pkg/changes/heroes.py`, `tests/changes/test_archive.py`
- **Steps:** Archive matchups for Living Legend, banned or SAGE sit-out heroes; restore them with a notice when the hero
  is legal again. Never delete.
- **Done:** `test_archive_then_restore_with_notice` passes.

### T86: Forked decks

- **Files:** `pkg/services.py`, `tests/test_fork.py`
- **Steps:** A new deck (a first import, or "new deck" on T26b's target choice) can copy tags, rules, matchups
  and opponent tags from an existing deck.
- **Done:** `test_fork_copies_state` passes.

### T87: UI: review screen

- **Files:** `pkg/ui/pages/review.py`
- **Steps:** Show "review pending" on the deck; list causes with their matchups and before/after; Follow/Preserve for
  all or per matchup; a breaks table with fixes; an apply button.
- **Done:** checked by hand: move a card main→side in the tool's split editor (Fabrary's exports don't carry the
  split), review, Preserve, and confirm the PDF is unchanged.

### T88: UI: card-db update screen

- **Files:** `pkg/ui/pages/carddb.py`
- **Steps:** "Check for update", the summary, apply into review, and the new-hero suggestion.
- **Done:** checked by hand with the fixture version. **M5 complete.**

---

## M6: Suggestions

### T89: Pattern: shared opponent tag

- **Files:** `pkg/engine/suggest.py`, `tests/engine/test_suggest_opp_tag.py`
- **Steps:** Find a card brought in against every hero with tag T and suggest a general rule.
- **Done:** `test_arcane_heavy_pattern` passes.

### T90: Pattern: shared card tag

- **Files:** same files, `tests/engine/test_suggest_card_tag.py`
- **Steps:** Find concrete cuts that all share a card tag across matchups with a common opponent tag, and suggest one
  tag rule.
- **Done:** `test_slow_cuts_pattern` passes.

### T91: Pattern: missing tag

- **Files:** same files, `tests/engine/test_suggest_missing_tag.py`
- **Steps:** Find a card brought in against heroes that share no tag, and suggest tagging them together.
- **Done:** `test_missing_tag_suggestion` passes.

### T92: Suggestion preview & apply

- **Files:** `pkg/engine/suggest.py`, `tests/engine/test_suggest_apply.py`
- **Steps:** Preview every matchup whose resolved deck would change; for each, accept or switch the new rule off there.
  Then offer to fold frozen rules back into a tag rule.
- **Done:** `test_preview_includes_untouched_matchups` and `test_reject_disables_rule_there` pass.

### T93: Suggestions after import + turn-order suggestion

- **Files:** `pkg/importers/fabrary/matchups.py`, `pkg/engine/suggest.py`, `tests/engine/test_turn_order_suggest.py`
- **Steps:** Run pattern detection after the matchup import. Suggest a turn-order override when the hero is tagged
  "always goes first" and the deck default is second, or the reverse.
- **Done:** `test_turn_order_suggestion` passes.

### T94: UI: suggestions panel

- **Files:** `pkg/ui/pages/suggestions.py`
- **Steps:** List the suggestions as info flags with preview, accept and dismiss.
- **Done:** checked by hand. **M6 complete.**

---

## Future (not scheduled)

- **Living Legend format support** (owner request, 2026-11-11): every CC hero and every hero that has become a Living
  Legend is legal in Living Legend. Needs its own `FormatRules`, legality column from the vault snapshot (the vault
  already reports a "Living Legend" format), and **restricted** cards: a decklist may hold at most one copy of a
  restricted card. "Restricted" is currently only used in Living Legend, so T13a treats it as legal and nothing else
  handles it until this format is added.
- **Richer matchup targets** (owner request, 2026-11-12): separate plans for going first vs second against the same
  hero (common; Fabrary users fake it with two matchups such as "Cindra First" / "Cindra 2nd"); plans against a
  specific deck type of a hero with several builds, or a specific player (open-decklist invitationals); matchups
  that target a class or an archetype (Fabrary offers "Aggro" / "Fatigue"). Until then the T51 import asks the user
  to map such matchups onto heroes.
- **Hero change on sync (baseline a hero swap)** (optional, owner decision 2026-11-13): sync a Fabrary deck whose
  hero changed into the saved deck instead of failing. The engine support exists but is hidden since T26b:
  `stage_sync(..., allow_hero_change=True)`/`confirm_sync` stage and apply a hero change (`set_hero`, the
  loadout choice is cleared), tested; by default `stage_sync` refuses it (`SyncError`), and `pick_target` offers
  only a new deck (`LINK_OTHER_HERO`) and never lists other-hero decks. Enabling it means a UI path passing
  `allow_hero_change=True`.
- **Final equipment/weapon icon art** (owner, T27): the icons in `ui/icons.py` are placeholders.
- **Official card database as the card-data source** (owner wish, restated 2026-11-14): move card data from the
  community flesh-and-blood-cards set to Legend Story Studios' card vault (https://cardvault.fabtcg.com/; T13a
  already takes legality from it). Trigger: the owner's export with "Violent Gusto" fails because the newest
  community release (v8.2.0, pinned) lacks it; the card is only on an unreleased community branch, while the
  vault already lists it. Revisit together: wait for a community release vs. switch source (owner: "revisit later").
- **Live Fabrary sync** (T14, 2026-11-12): Fabrary's GraphQL API (`docs/fabrary.md`) returns the deck, the exact
  main/side split and all matchups, but rejects non-browser clients. No access request for now (owner decision
  2026-11-13). If the developer grants access, a live fetch could replace re-pasting exports and the split
  inference.

---

## Verification (end to end)

- `uv run prek run --all-files` and `uv run pytest --cov` (including `-m slow`) are green after each milestone.
- After M3: import a real deck, build three matchups, export both PDF modes, and check them by eye.
- After M5: run the main→side move scenario from T87 and check that the Preserve result keeps the PDF byte-identical in
  its matchup content.
