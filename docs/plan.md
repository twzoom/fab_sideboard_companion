# FaB Sideboard Companion: Task Plan

## Context

`docs/spec.md` describes the whole product: a Python engine with SQLite storage, a Streamlit UI and a WeasyPrint PDF. The
plan breaks it into small sequential tasks in roadmap order (M1 to M6). Each task follows test-first: write the named
test, make it pass, then run the checks in `CLAUDE.md`. Paths are relative to `src/fab_sideboard_companion/`
(shortened to `pkg/`) or to `tests/`.

**Global Definition of Done for every task:** the named test passes; `uv run prek run --all-files` is green; there is no
coverage regression below 85%.

**Status tracking:** each task has a `- **Status:**` line: `Not started`, `In progress`, or `Done (YYYY-MM-DD)` plus any
notes the next task needs. A task with no status line has not been started. The next task to work on is the first one
that is not `Done`.

**Archive:** finished milestones move to `docs/plan_archive.md` with their full Status notes (APIs, names chosen,
deviations, owner decisions). Look a task up there when later work builds on it.

**Next up:** T32b

---

## M1: Foundations (CC only)

Done (2026-11-14): T1–T27 (card data, legality, formats, decklist and loadout, Fabrary import, store, sync, Streamlit
import and deck view). Tasks and Status notes: `docs/plan_archive.md`.

---

## M2: Matchups

### T28: Inferred tags

- **Files:** `pkg/engine/tags.py`, `tests/engine/test_inferred_tags.py`
- **Steps:** `inferred_tags(card) -> set[str]`, with tags like `pitch:1` (`pitch:0` for white cards), `cost:0`,
  `type:attack`, `defense:3`, `kw:go-again`, `kw:arcane-barrier`, `class:...`, `talent:...`.
- **Done:** `test_inferred_tags_snapshot` (syrupy) over the fixture cards passes.
- **Status:** Done (2026-11-14). `engine/tags.py`: `inferred_tags(card) -> frozenset[str]` (frozenset, not set), a pure
  function of the `Card`. Tag format `prefix:slug`; prefix constants `PITCH COST POWER DEFENSE TYPE CLASS TALENT KEYWORD`
  (`"pitch"`, ..., `"kw"`), `PREFIXES` (all of them), `tag(prefix, value)` builds one, `NO_DEFENSE = "none"`,
  `is_play_keyword(slug)`. Rules (owner, 2026-11-14): `pitch:0..4` (white is `pitch:0`); `cost:N` / `power:N` only when
  not None (power added beyond the original list); defense None or 0 gives only `defense:none` (also variable `*`
  defense; 0 merged by owner decision), else `defense:N`; `type:<slug>` only for the `TYPE_TAG_WORDS` allowlist (card types,
  equipment slots; owner decision) plus `card.named_heroes` monikers (`type:scurv`, `type:arakni`, `type:puffin` for Polly Cranka); weapon kinds, 1h/2h,
  generic, young, hero, token, set names, macro/event etc. give none and a slow test fails on any new type word,
  `class:` / `talent:` from `card.classes` / `card.talents` (hybrids get both sides, generic none); numbered keywords
  (last slug segment a number or `x`) give both `kw:ward` and `kw:ward-x`. Dropped keywords: `*-specialization`,
  `essence-of*`, `legendary`, card-type words (`_CARD_TYPE_KEYWORDS`: pinned data has `attack`, `attack-reaction`,
  `instant`), and, on a card whose `essence` covers them, fragments made only of supertype words / `and` (`ice`,
  `and-lightning` from Bravo's split Essence list; `is_play_keyword(slug, essence)`); real keywords with a supertype word (`channel-ice`, `ice-bond`, `earth-and/or-ice-fusion`) stay. Layering: `inferred_tags` lives in `engine`; `domain` must never import `engine`, so T30's
  `DeckTags.tags_for` takes the inferred tags as a parameter (or lives in engine). Shared test factory:
  `tests/factories.py` (`make_card`; the type checker's `search-path` has `.` for it). Syrupy snapshot files are forced to LF in `.gitattributes`.

### T29: Tag rankings

- **Files:** `pkg/domain/tags.py`, `tests/domain/test_rankings.py`
- **Steps:** 1. `TagRanking(tag, order: list[CardKey])`. 2. `sync_members(current)` appends new cards at the bottom and
  drops removed ones. 3. `move(key, index)`.
- **Done:** `test_new_cards_join_bottom` and `test_reorder` pass.
- **Status:** Done (2026-11-14). `domain/tags.py`: `TagRanking(tag: str, order: tuple[CardKey, ...] = ())`, a frozen
  dataclass (no `slots`; immutable like `CardKey`/`DeckList`, so the store and UI replace a ranking rather than edit it;
  `order` is a tuple, not the plan's list). Duplicate keys raise `ValueError`. `sync_members(current: Iterable[CardKey])`
  returns a new ranking: kept cards keep their order, leavers are dropped, joiners go below sorted by `CardKey`
  (name, then pitch), independent of input order and duplicates; a returning card is new (no remembered position), so
  first fill is alphabetical. `move(key, index)` returns a new ranking with `key` at `index` (0 = top, `0..len-1`, no
  negative indexes): `ValueError` for an unranked key, `IndexError` for a bad index. Also `position(key)` (ValueError if
  absent), `key in ranking`, `len(ranking)`. The tag is a plain str (no engine import); T30 wraps a ranking per tag.
  Runtime checks like `CardKey`: blank tag -> `ValueError`; `order` not a tuple of `CardKey` -> `TypeError` (T48 must
  pass `tuple(...)` when loading from JSON/SQL; no `prefix:slug` check, since `core` and role tags have no prefix).
  Equality and hash are by value (tag plus order); a ranking is replaced, never edited in place, and a stored order
  cannot hold duplicates. Tested by `tests/domain/test_rankings.py` (and, from T30, `test_deck_tags.py`).
  docs/spec.md got the alphabetical clause.

### T30: Role tags, core lock, opponent tags

- **Files:** `pkg/domain/tags.py`, `tests/domain/test_deck_tags.py`
- **Steps:** 1. `DeckTags`: role tags per CardKey, a `core` set, and opponent-hero tags per hero, all per deck. 2.
  `tags_for(card)` returns inferred plus role tags.
- **Done:** `test_core_is_a_tag_with_ranking` and `test_opponent_tags_per_deck` pass.
- **Status:** Done (2026-11-14). `domain/tags.py`: `DeckTags(role, core, opponent, rankings)`, a frozen dataclass (no
  `slots`) holding everything one deck sets; methods return a new value, equality/hash by value, picklable. Fields
  (relational, so T48 rows map 1:1): `role: frozenset[tuple[CardKey, str]]` (card, role tag), `core:
  frozenset[CardKey]`, `opponent: frozenset[tuple[CardKey, str]]` (hero, opponent tag; the hero is its pitchless
  `CardKey`, like `Deck.hero_name/hero_pitch`, non-white pitch -> `ValueError`), `rankings: frozenset[TagRanking]`
  (at most one per tag). `__post_init__` checks types strictly (frozensets, not sets; `TypeError`) and names (stored
  names must already be trimmed and valid; `ValueError`). Methods: `role_tags(key)`, `role_tag_names`,
  `add_role_tag(key, name)`, `remove_role_tag(key, name)`, `lock(key)`, `unlock(key)`, `tags_for(key, inferred:
  frozenset[str]) -> frozenset[str]` (inferred | role tags | `{"core"}` when locked: `core` is a tag with its own
  ranking, so T35 can read `ranking("core")` or `deck_tags.core`; owner: `core` can't be a tag-swap cut tag, see
  T31), `opponent_tags(hero)`, `opponent_tag_names`, `add_opponent_tag(hero,
  name)`, `remove_opponent_tag(hero, name)`, `ranking(tag)` (an empty `TagRanking` when absent), `move(tag, key,
  index)` (T29 errors), `sync_rankings(inferred: Mapping[CardKey, frozenset[str]])`. Removals of absent entries are
  no-ops. Naming (owner + PM, 2026-11-14): names are stored exactly as typed (no case or space folding; `"Anti Aggro"`
  and `"anti-aggro"` differ), outer whitespace trimmed (`str.strip`), blank -> `ValueError`, non-str -> `TypeError`.
  Role tags (`role_tag_name(name)`) also refuse `core` in any case (use `lock`) and any name starting with an inferred
  prefix + `:` in any case (`pitch:`, `Kw:x`; `pitch 1` and `cost-2` are fine). Opponent tags (`opponent_tag_name`)
  are a separate vocabulary: only trim + blank check (`core`, `kw:x` allowed); they never enter `tags_for` or
  rankings. Layering: the prefix constants `PITCH ... KEYWORD` and `PREFIXES` moved from `engine/tags.py` to
  `domain/tags.py` (plus `CORE = "core"`); `engine/tags.py` imports them, so import them from `domain.tags`
  (`tag()`, `NO_DEFENSE`, `TYPE_TAG_WORDS` stay in engine). Rankings: membership is the current decklist, never
  role tags alone. The only membership input is `DeckList.card_keys` (new: every key in all five zones, main,
  default loadout, side cards, side equipment, Demi-Heroes; never the hero): call
  `sync_rankings({k: inferred_tags(db.get(k)) for k in decklist.card_keys})`; never pass a narrower zone set, or
  ranking positions of the left-out cards (e.g. equipment) are silently dropped. `sync_rankings` adds role tags and
  `core` via `tags_for`, syncs each tag's ranking with `TagRanking.sync_members` (kept order, joiners at the bottom
  alphabetically) and drops rankings of tags no current card has. Owner decision (2026-11-14): role tags and locks
  on cards that leave the decklist are kept (just unranked). Edits do not touch rankings: call `sync_rankings` after
  them (T53 syncs and saves after an edit). **Before resolving (T40/T49) callers MUST sync in memory against the
  current decklist and card data**: a card-data update changes inferred tags without any `DeckTags` edit. Dual
  resolution (T73) syncs each side against its own decklist and card data. A sync against a staged decklist (T80)
  must not be saved before the review is approved: it would delete the approved positions of removed cards. The
  rankings lookup is a `cached_property`, not a field (`fields()`/`asdict()` show the four fields only);
  `TagRanking` also refuses a non-str tag (`TypeError`). No engine helper was added. Not done here: copying tags to
  a forked deck.

### T31: Rule model

- **Files:** `pkg/domain/rules.py`, `tests/domain/test_rules.py`
- **Steps:** 1. `Condition(opponent_tags, classes_talents)`. 2. A `Scope` that is either General or Hero(name). 3.
  Action variants: `ConcreteSwap(outs, ins)`, `TagSwap(cut_tag, n_out, add_tag, n_in, concentrate)`,
  `AddCut(key, delta)`, `LoadoutChange(slot, item)`. 4. `Rule(id, scope, condition, actions, priority)`.
  Owner decision (2026-11-14): `core` (`domain.tags.CORE`) is refused as a `TagSwap` cut tag, so "−N tagged core"
  can't be saved (every core card is protected); "+N tagged core" is allowed. Tag strings match exactly as typed
  (T30).
- **Done:** `test_rule_json_roundtrip` passes for every variant (used for storage).
- **Status:** Done (2026-11-14). `domain/rules.py`: frozen strict pydantic models (`frozen=True, strict=True,
  extra="forbid"`, like `Card`; hashable, equality by value; every invalid value raises `pydantic.ValidationError`).
  **Building in code (T51, T53/T54):** pass tuples, frozensets, `CardKey` instances, enum members and model
  instances (a dict for a nested model happens to validate but is not the API). Change a rule with
  `rule.replace(**changes)` (rebuilds and validates); never `model_copy(update=...)`, which skips validation.
  **Deviations:** `TagSwap` has one `count` for both sides, not `n_out`/`n_in` (owner); the plan's
  `LoadoutChange(slot, item)` became three action kinds (owner redesign, below); `Rule` gained an optional `name`.
  **Condition:** `Condition(opponent_tags: frozenset[str] = {}, classes_talents: frozenset[str] = {})`, at least
  one entry; opponent tags trimmed/non-blank, matched exactly; `classes_talents` are class/talent slugs from
  `SUPERTYPES` (`"wizard"`, `"ice"`, not `class:wizard`). `Condition.matches(*, opponent_tags, supertypes,
  essence) -> bool` is "any of everything" (owner): ANY listed opponent tag OR ANY listed class/talent, where the
  hero's Essence counts like its own supertypes (pass `card.supertypes` and `card.essence`). **Scope:**
  `GeneralScope()` (constant `GENERAL`) or `HeroScope(hero: CardKey)` (pitchless, like T30's opponent tags).
  **Actions** (`Action` union, discriminator `kind`; counts are 1..`MAX_COUNT` = 99):
  `ConcreteSwap(outs, ins)` (`kind "concrete_swap"`): `tuple[CardCount(key, count), ...]` per side, held sorted by
  key, each card once per side, never on both sides, not both empty, counts may differ; `ConcreteSwap.of(outs:
  Mapping[CardKey, int], ins)`, `out_counts`/`in_counts`. `TagSwap(cut_tag, add_tag, count, concentrate=False)`
  (`"tag_swap"`): tags trimmed/non-blank (inferred or role); `core` in any letter case refused as the cut tag
  (like T30's role tags), allowed as the add tag; the same tag on both sides is allowed (owner: the cut picks from
  the match deck, the add from the sideboard, so "-2 slow, +2 slow" is an upgrade). `AddCut(key, delta)`
  (`"add_cut"`): -99..99, not 0. **Loadout actions** (owner redesign; `LoadoutAction = ZoneChange | HandsChange |
  ModularChange`, separate kinds rather than one `LoadoutChange` with variants, because each has its own fields and
  JSON kind): `ZoneChange(zone: EquipZone, item: CardKey | None)` (`"zone_change"`; `item` required, `None` =
  zone left empty, JSON `null`); `HandsChange(items: tuple[CardKey, ...])` (`"hands_change"`; the FULL resulting
  hands setup, 0..`MAX_HAND_ITEMS` = 2 keys, sorted like `Loadout.hands`, a repeated key = two copies, empty = no
  hand items; subject `loadout.HANDS_SUBJECT`); `ModularChange(item: CardKey, wear: bool)` (`"modular_change"`;
  wear or remove a zone-less modular item; placement is the tool's, as in `assign_modular`; subject
  `loadout.MODULAR_SUBJECT`). Only structure is checked here; fit against card data is T39's. The Fabrary import
  derives these from each matchup's equipment pool and emits only differences from the default loadout (T51).
  Models share `revalidate_instances="always"`, so nested instances (also via `replace`) are re-checked; rule names
  also refuse control characters (Unicode category Cc). `MAX_HAND_ITEMS` is `hero_slots.HAND_SLOTS`. **Rule:**
  `Rule(version=1, id, name=None, scope, condition=None, actions, priority)`: `name` optional, trimmed, non-blank,
  at most `MAX_NAME_LENGTH` = 60 characters; flags and lists show it when set and fall back to an action summary
  otherwise (T40/T41/T54). `actions` a non-empty tuple, run in order. A general rule needs a `Condition`; a hero
  rule has `condition=None` (not an empty condition, which would read "matches every hero", the case the owner
  refused). `rule.hero` gives the hero or None. **Order (PM decision):** `priority` is the ONLY source of rule
  order, for general and hero rules alike: within a scope (the deck's general rules, or one hero's rules) lower
  first, ties by id; a strict int in the signed 64-bit range (`MIN_PRIORITY`..`MAX_PRIORITY`, SQLite INTEGER).
  Reordering in the UI rewrites priorities (T54/T55); the matchup stores no rule order (T32). **Ids:**
  `new_rule_id()` = `str(uuid.uuid7())` (time-ordered); `id` must be a canonical lowercase hyphenated UUID string.
  Not the deck scheme: the tool's deck ids are SQLite integers assigned on insert, and `domain/deck_id.py` checks
  Fabrary's ULIDs; rules need ids before they are saved (T51 import, T78 freeze, T92 suggestions), and T86 forks
  and T51's per-hero copies just make new ones. **JSON (T48):** `rule.to_json()` / `Rule.from_json(str | bytes)`;
  `{"version": 1, "id", "name": str | null, "scope": {"kind": "general"} | {"kind": "hero", "hero": {"name",
  "pitch"}}, "condition": {"opponent_tags": [...], "classes_talents": [...]} | null, "actions": [...],
  "priority"}`; actions: `{"kind": "concrete_swap", "outs": [{"key": {"name", "pitch"}, "count"}], "ins": [...]}`,
  `{"kind": "tag_swap", "cut_tag", "add_tag", "count", "concentrate"}`, `{"kind": "add_cut", "key", "delta"}`,
  `{"kind": "zone_change", "zone": "head".."legs", "item": key | null}`, `{"kind": "hands_change", "items":
  [key, ...]}`, `{"kind": "modular_change", "item", "wear"}` (module docstring has an example). Output is stable
  (every field written in a fixed order; sets, swap sides and hand items sorted). Loading refuses: a missing or
  other `version` (`RULE_JSON_VERSION`; a format change bumps it and migrates stored rules), unknown fields and
  kinds, missing REQUIRED fields (fields with a default, i.e. `name`, `condition`, `concentrate`, a swap side, a
  condition set, may be left out and take it), a card key without an explicit `pitch` or with extra fields,
  `true`/`1.0`/`"1"` for ints, out-of-range numbers, duplicate set entries, plus every model check. T48: store
  the whole rule JSON as TEXT and load it with `from_json` (`model_validate` on an already-parsed dict fails in
  strict mode); don't duplicate scope or priority in separate columns unless one is clearly the source and the
  other derived (e.g. an indexed hero column written from the JSON). Layering: `CLASSES`, `TALENTS` and
  `SUPERTYPES` moved from `cards/mapping.py` to `domain/cards.py` (mapping imports them), so domain validates
  classes/talents without importing `cards`. Tests: `tests/domain/test_rules.py` (roundtrip per action variant x
  scope, several actions, the exact JSON shape, bounds, `replace`, every validation and malformed-JSON case, a
  Hypothesis roundtrip property). docs/spec.md rules section updated.

### T31a: Card data from the official card vault CSV

Owner decision (2026-11-15): switch fully from the community flesh-and-blood-cards set to Legend Story Studios'
card vault. T31a switches the card data; T31b switches legality and removes what is left of the community data.

- **Files:** `scripts/fetch_cards.py`, `pkg/cards/schema.py`, `pkg/cards/mapping.py`, `pkg/cards/database.py`,
  `pkg/cards/legality.py`, `pkg/cards/keywords.py` (new), `tests/cards/`, `tests/fixtures/cards_sample.csv`
  (replaces `cards_sample.json`), `tests/fixtures/legality_sample.json`, `docs/card_data.md`, `.gitignore`,
  `.github/workflows/ci.yml`, `CLAUDE.md`
- **Source (PM analysis 2026-11-15):** `https://d1pn9y8e99aays.cloudfront.net/public_card_data.csv` (the "Download
  Card Data" link on cardvault.fabtcg.com; ~34 MB, 49k rows). One row per printing per language (en, fr, ja, it,
  de, es, ...); `card_id` is one per name + pitch (5,389 cards, the same ids as the committed vault legality
  snapshot) and every card has an English printing. Game fields: `face_1_true_*` (name, pitch `""`/1-4, cost,
  power, defense, life, intellect, typebox, textbox, traitbox) and `face_1_talents/classes/types/subtypes`
  (`;`-separated lists; `subtypes` writes hands as `(1H)`/`(2H)`; `talents` also holds type-line words such as
  hero monikers `Puffin`, `Scurv`, `Arakni` and `Omens of the Third Age`). `face_2_*` is the back face: on a
  `--` card_id (`singularity-1--teklovossen-the-mechropotent`, 59 cards) it is a double-faced card; on other ids
  it is a back-to-back printing of some prints (young heroes, tokens) and is ignored. Split cards use `||` in
  name and textbox (`Comet Storm||Shock`, 11 cards). No keyword column, no legality. Per printing: `rarity`,
  `set_code`, `product_name`. Non-English rows can disagree (Heaven's Claws); English rows were consistent in
  the sample. Only 2 names differ from community v8.2.0 beyond `||` (`Knife through Butter`, `Gate to
  i'Arathael`); owner: no stored-data migration, they re-import. All but 3 community cards are in the CSV
  (`Ezy Sqeez Bookie Syndicate` spelling, the `Inner Chi` back face, the Macro `Intellect Penalty`).
- **Steps:**
  1. **Fetch** (owner: download at setup, not committed): `fetch_cards.py` downloads the CSV with a plain client
     User-Agent to `data/cards/<version>/public_card_data.csv`, version `vault-YYYY-MM-DD-<first 8 hex of its
     SHA-256>`, and writes `data/cards/VERSION` (now gitignored) plus a local hash file that `CardDatabase.load`
     checks (`CardDataError` on a truncated or edited file). No tracked pin: the URL always serves the latest, so
     `data/cards/card.sha256` goes. CI fetches on each run (cache by date at most). Slow tests on real data
     check invariants, never exact counts, since the data changes under them; a new LSS release that brings an
     unknown type word or keyword turns CI red on purpose (decide with the owner).
     Note (2026-11-17, owner, T31b): CI no longer fetches (fabtcg.com answers GitHub runners with 403); the
     real-data tests run only locally, so an unknown type word or keyword shows up in a local run.
  2. **Schema:** a strict pydantic row model; the header must be exactly the expected columns (fail loudly on a
     format change). Keep English rows, group by `card_id`; the game fields must agree across a card's English
     printings or the load fails naming the card. Keep each card's rarities, set codes and product names (T31b).
  3. **Mapping** to the existing `Card` model: name = `face_1_true_name` with `||` written ` // ` (as today), pitch
     `""` -> `Pitch.WHITE`, 4 = purple (`Soul of Existence`); cost/power/defense as today; `types` = slugs of the
     class, talent, type and subtype words (hand use as today); hybrids from the typebox ` / `; Essence,
     Specialization and `named_heroes` as today. A `--` card_id gives the front `Card` (with `back_face_types`)
     and a back-face `Card` from `face_2` (`is_back_face`), one per distinct back-face key (`Inner Chi` backs 12
     cards). The vault names the front, so `MUTUAL_FRONT_BACKS` goes (check Levia is the front).
  4. **Keywords** (owner: every bold keyword): `Card.keywords` = every `**bold**` term in the textbox that is a
     known keyword, also keywords a card gives to other cards. Compounds are split (`Legendary Viserai
     Specialization` -> `legendary`, `viserai-specialization`; Essence as today). Ability labels (`Action`,
     `Attack`, `Instant`, `Once per Turn Action`, `Attack Reaction`, ...) are not keywords. A committed vocabulary
     in `cards/keywords.py`, seeded from the community v8.2.0 `card_keywords` plus keyword-like bold terms of the
     CSV (list the additions for the owner); a slow test fails on any bold term that is neither a keyword nor in
     a reviewed non-keyword list (as `TYPE_TAG_WORDS` does for type words). Numbered keywords keep their number.
  5. **Legality, interim until T31b:** join the committed vault snapshot by `card_id` (exact). Drop name
     matching (`normalize_name` for legality, `VAULT_NAME_ALIASES`) and the community-flag fallback; a back face
     takes its front's status; a card missing from the snapshot fails loudly. The snapshot's
     `community_version` check goes.
  6. **Name lookup** (owner): looking a card up by name tries the exact name, then a loose match (case, accents,
     quotes, hyphens) accepted when exactly one card matches; otherwise `UnknownCardError` with suggestions as
     today. The Fabrary importers use it (settles the open "Olé" question).
  7. **Fixtures and tests:** `tests/fixtures/cards_sample.csv` holds the real English vault rows of today's
     fixture cards plus `Soul of Existence` and `Violent Gusto`; `legality_sample.json` keyed by `card_id`.
     Update tests that relied on community quirks (the `soul_of_existence` export now imports) and the syrupy
     snapshots (inferred tags change with the keyword rule; owner accepted).
  8. **Remove the community card data:** no `card.json` download; `docs/card_data.md` rewritten for the CSV (its
     legality section stays until T31b); `CLAUDE.md` card-data bullet; module docstrings. The owner deletes the
     local `data/cards/v8.2.0/`.
- **Done:** `test_vault_csv_mapping` (fixture rows -> cards: double-faced, split, hybrid, perched, Essence,
  Specialization, pitch 4), `test_keywords_every_bold_keyword`, `test_name_lookup_loose_unique` and the slow
  real-data invariant tests pass. Report for the owner: a diff against community v8.2.0 over the shared cards
  (which fields changed for how many cards, with examples: types, keywords, cost/power/defense, equip zone, hand
  use, perched). Owner check by hand: their real exports (incl. `Violent Gusto`) import.
- **Status:** Done (2026-11-15). Layout: `data/cards/<version>/public_card_data.csv` + `SHA256SUMS`
  (`<sha256>  public_card_data.csv`, sha256sum format, T31b adds its JSON lists there) and `data/cards/VERSION`
  (gitignored now, like the version folders); version `vault-YYYY-MM-DD-<8 hex>` (`database.card_data_version`,
  `VERSION_PATTERN`); identical data keeps its earlier version; old folders are kept. `card.sha256` is gone. API:
  `cards/schema.py` `RawRow` (all 56 columns, `COLUMNS` = its fields), `RawFace`, `RawPrinting`, `RawCard(card_id,
  front, back, printings)` with `rarities`/`set_codes`/`product_names` (for T31b), `parse_raw_cards(text)`,
  `load_raw_cards(path)`, `CardDataError` (moved here, re-exported by `database`). `cards/mapping.py`:
  `map_cards(raws, legality: LegalityIndex)` (legality now required), `map_face(face, *, vault, ...)`,
  `type_words`, `map_name`, `combined_vault`, `MULTI_WORD_TYPES`; `MUTUAL_FRONT_BACKS` and the community-flag
  fallback are gone (`legality_source` is always VAULT; T31b removes it). `cards/keywords.py`: `KEYWORDS`,
  `NUMBERED_KEYWORDS`, `NON_KEYWORDS`, `COMPOUND_KEYWORDS`, `parse_keywords`, `unknown_terms`. `cards/legality.py`:
  `LegalityIndex` keyed by `card_id` (`get(card_id)`), `normalize_name`/`vault_key`/`VAULT_NAME_ALIASES`/
  `VAULT_FORMATS` gone, `community_version` kept in the model but unchecked; a card missing from the snapshot
  raises `LegalityError`. `cards/database.py`: `installed_version()` (was `pinned_version`), `check_card_data`,
  `read_hash_file`, `loose_name`, `CardDatabase.by_name` (exact, then loose when one name matches),
  `real_name(name)`, `find(key)`; `from_path`/`from_raw` need the legality snapshot. Deviations: types come from
  the type line, not the vault's type columns (they disagree on 14 cards, `docs/card_data.md`);
  `scripts/fetch_legality.py` and its tests are removed now (it needed the community data; the committed snapshot
  stays until T31b); the fetch verifies the full load before writing. Importers: text lines, heroes, sheet names
  and matchup change keys resolve loosely (`find`), the "not spelled like the card" errors are gone, the missing
  card hint says "not in the card data". Tests updated because the data changed: tag snapshot (granted keywords,
  new fixture cards), `KNOWN_DROPPED_TYPES` (+shears, zombie, disease, outbreak; -placeholder-card), weapon icons
  (+shears placeholder, 25), Soul of Existence imports now (unknown-card tests use `db_without_soul`), exact real-data
  counts in importer tests made invariants, hero text tests read the CSV (`tests/factories.hero_texts`). The
  community diff report is in the T31a hand-off (PM). Decisions of 2026-11-15 (review round 1): inflected bold
  forms (boosted, frozen, marked, wagered, ...) are NOT keywords (owner: ignore); "Legend of the Watery Grave"
  counts as Legendary (owner); Necromancer action/instant equipment are deck cards (owner); the vault's
  placeholders (`Placeholder Weapon`/`Equipment`) are non-deck entries (owner; mapping gives every `Placeholder
  ...` name the type `placeholder-card`, and non-deck entries, Event equipment included, are no longer
  `is_equipment`/`is_weapon`); the fetch keeps failing on a card the legality snapshot lacks until T31b (owner,
  no degraded mode); reminder text `_(...)_` is ignored for keywords (PM).

### T31b: Legality from LSS's policy pages

- **Files:** `scripts/fetch_cards.py`, `pkg/cards/legality.py`, `pkg/cards/mapping.py`, `pkg/domain/cards.py`,
  `pkg/formats/validate.py`, `tests/cards/`, `tests/formats/`, `docs/card_data.md`; removed:
  `scripts/fetch_legality.py`, `data/cards/legality/`, `data/cards/legality.sha256`
- **Steps:**
  1. **One fetch builds both** (owner): `fetch_cards.py` also fetches
     `https://fabtcg.com/rules-and-policy-center/card-legality-policy/` and `.../special-use-promos/` with a
     browser User-Agent (fabtcg.com answers 403 to plain clients; the owner allowed it, `CLAUDE.md`), and the
     vault products list `https://api.cardvault.fabtcg.com/carddb/api/v1/products/` (plain client; 10 per page,
     ~67 pages, filters ignored; 1 s apart). It writes the parsed lists as JSON (not the HTML) next to the CSV,
     covered by the local hash file. Parsing fails loudly when a section is missing or a name matches no card (an
     alias table for page typos such as `Briar, Warden of Thorn`). If CI can't reach fabtcg.com, report it; no
     workarounds.
  2. **Rules** (policy page, last updated 2026-09-18): **CC** = every card except young heroes, Living Legend
     heroes and their signature weapons (the "Living Legend Heroes" table), the CC ban list, and special use
     promos. **SAGE** = cards with a printing at common, rare, basic or token rarity (promo, marvel,
     promo-marvel, gold, gold-marvel, majestic, super-rare, legendary and fabled don't count; Super Rare is its
     own rarity, legal only when reprinted at rare or lower, owner); heroes need the Young subtype; except
     benched heroes (the table), the SAGE ban list and special use promos. Ban entries `Name` cover every pitch,
     `Name (Red)` one. Banned stays "legal + banned" as today; Living Legend heroes get `living_legend=True`.
  3. **Unreleased cards** (owner): `Card.release_date` = the earliest English product release date among its
     printings (products list). Unreleased cards are legal under the rules above; deck validation adds a Warning
     naming them and their release dates while the system date is before it, and it disappears on release (the
     date is a parameter, tests pass one). T42 adds the same warning to matchups.
  4. **Remove** the committed vault snapshot, `fetch_legality.py`, `LegalitySource` / `Card.legality_source`;
     update docs. Before deleting, report every status difference against the 2026-11-11 vault snapshot, with
     its cause (Mastery Pack Assassin released 2026-11-14, Super Rare, ...), for the owner.
- **Done:** `test_policy_page_parse` (small hand-made HTML fixtures, no copied pages), `test_cc_sage_rules` and
  `test_unreleased_warning_until_release_date` pass; the setup fetch builds a working database from scratch.
- **Status:** Done (2026-11-17). Layout: `data/cards/<version>/` holds `public_card_data.csv` and `legality.json`;
  `SHA256SUMS` lists both (`DATA_FILES` order, `hash_file_content`); the version's hash part is now the first 8 hex
  of the SHA-256 of `SHA256SUMS` (a new ban alone makes a new version); a folder without `legality.json` fails to
  load (`CardDataError`: fetch again). API: `cards/policy.py` (`POLICY_URL`, `PROMOS_URL`, `parse_policy(policy_html,
  promos_html) -> PolicyLists(special_use_promos, living_legends: LivingLegend(hero, weapons), cc_banned:
  BanEntry(name, pitch 1-3|None), benched, sage_banned)`, `parse_policy_page`, `parse_promos_page`, `page_blocks`,
  `PolicyPageError`; html.parser, text only); `cards/products.py` (`PRODUCTS_URL`, `parse_products_page`,
  `release_dates`, `ProductsError`); `cards/names.py` (`loose_name`, moved from `database`); `cards/legality.py`
  (`LegalityData(policy, release_dates)`, `parse_/load_/dump_legality_data`, `LEGALITY_FILE`, `CardFacts`,
  `CardLegality(cc, sage, living_legend, release_date)` with `status(fmt)`, `decide(facts, data) -> {card_id:
  CardLegality}`, `combine` for back faces, `SAGE_RARITIES`, `KNOWN_RARITIES`, `PAGE_NAME_ALIASES`, `LegalityError`);
  `mapping.card_facts(raw)`, `map_cards(raws, legality: LegalityData)`, `map_face(..., legality=CardLegality)`;
  `Card.release_date` (`None` = no known date, unreleased; round 2) and `Card.released_by(today)`;
  `formats/validate.py` `unreleased_flag(cards, today, subject="decklist")` (code `deck.cards_unreleased`, Warning,
  condition = the cards with their dates, so an ack lasts until that set changes) and `validate_deck(...,
  *, today)` (hero included); `ui/services.today()`. **T42 reuses `unreleased_flag` with its own subject.**
  `scripts/fetch_cards.py`: `download` (browser headers for fabtcg.com only, `headers_for`; 3 retries with backoff
  on timeouts/connection errors/429/5xx), `fetch_products` (follows `next`, 1 s apart, max 300 pages, total must
  equal `count`), `build_legality`. Removed: `LegalitySource`, `Card.legality_source`, the snapshot
  `data/cards/legality/` and `legality.sha256`, `LegalityIndex`/`load_pinned_snapshot`/`combined_vault`.
  Owner decisions (2026-11-17): benched heroes stay SAGE "legal + banned" (the page says "not legal"; this keeps
  PDF format inference working), `benched` kept as its own list in `legality.json`; a benched entry is the exact
  card name (`Oscilio` does not bench `Oscilio, Scion of the Third Age`), and only a name that matches no card
  falls back to the one young hero with that moniker (a "matches several cards" error propagates); page dates
  (bench From/Until, Living Legend "effective Friday") are not read: a status changes when the page changes and
  the data is fetched again; where the vault and the page disagree the page wins (the vault's extra or missing
  entries are not used); a Living Legend's deck needs the text export (spec), follow-up T85a. **Release dates
  (owner):** `legality.json` `release_dates` holds only the products the CSV's English printings name
  (`products.release_dates(products, wanted)`), `null` when the products list gives no date or lacks the product
  (never a fetch failure); round 3 (owner, "unknown date + notice"): the products the list lacks entirely are also
  in `LegalityData.unlisted_products` (`products.unlisted_products`; must be `null` in `release_dates`), the fetch
  prints them as a notice, and the slow `test_downloaded_release_dates` fails while a card is only in such
  products; `legality.release_date(products, dates)`: the earliest dated non-pre-release product
  (`PRE_RELEASE_PREFIX` = `Pre-release - `, casefolded; Judge/Marketing/Pro Tour products count), else the
  earliest dated pre-release product (the fallback; no card is pre-release-only on 2026-11-17), else `None`.
  `Card.release_date is None` now means "no known date: unreleased" (`released_by` is False; test cards from
  `tests/factories.make_card` default to `RELEASED` = 2019-10-11); `unreleased_flag` names such cards
  "(release date unknown)" after the dated ones, condition value `None`. A product of the CSV missing from
  `release_dates` entirely still raises `LegalityError` (lists built for other data). Policy parser: under a
  Banned heading exactly one flat list (or none plus "There are no banned cards"); a second list, a table or a
  nested list (`Block.nested`) raises `PolicyPageError`, as does a nested promos list. Card ids with one name +
  pitch (`Olé`) pool rarities and products. `scripts/fetch_cards.py`: `read_cards`, `build_legality(get,
  products, sleep)`, `verify(raws, legality)`. **CI (owner decision 2026-11-17, after PR #1's CI failed):**
  fabtcg.com answers GitHub runners with 403, so CI no longer fetches the card data (the round-2/3 `card-data`
  job, cache and artifact are gone); the real-data tests skip there via `tests/factories.no_card_data()` and run
  only locally; the fetch, parsers and rules stay covered by hand-made fixtures (CI-like coverage without card
  data: 97.96%, target 85%). `FAB_REQUIRE_CARD_DATA=1` stays as a local switch that makes missing card data fail
  instead of skip (use it for the full-suite run before a task's final commit); `permissions: contents: read`.
  Tests: the Cindra and name-image PDF tests use the session fixture `pdf_card_db` (real data with Cindra and
  Kunai of Retribution CC legal again: Cindra became a Living Legend, so a PDF alone no longer imports her
  decks; `importers/CLAUDE.md`).
  The owner report against the 2026-11-11 snapshot is in the T31b hand-off (PM).

### T32: Matchup model

- **Files:** `pkg/domain/matchup.py`, `tests/domain/test_matchup.py`
- **Steps:** Fields: hero, disabled rule ids, turn_order (optional), short_note, full_note, fat_deck, acknowledged
  fingerprints. No rule order (PM decision, T31): a matchup's hero rules are the deck's rules with
  `HeroScope(hero)`, ordered by `Rule.priority` (ties by id). Owner decision (2026-11-17): stacking
  acknowledgments are deck-level, not on the matchup: a deck holds a set of `RulePair`s (two different rule ids,
  unordered), acknowledged once and quiet in every matchup where the pair overlaps.
- **Done:** `test_effective_turn_order_falls_back_to_deck_default` passes.
- **Status:** Done (2026-11-17). `domain/matchup.py`: `Matchup(hero, disabled_rule_ids=frozenset(),
  turn_order=None, short_note="", full_note="", fat_deck=False, acknowledged_fingerprints=frozenset())`, a frozen
  strict pydantic model like `Rule` (every invalid value raises `ValidationError`; `replace(**changes)` re-validates;
  no JSON form, T48 uses tables). `hero` pitchless (like `HeroScope`); `disabled_rule_ids` entries must be canonical
  rule ids (`rules._check_rule_id`), the model does not check the rules exist; fingerprints must be 64 lowercase hex
  characters (`flags.fingerprint_of`). **Notes (owner, 2026-11-17):** stored exactly as typed (no trimming, no length
  limit, newlines kept, control characters NOT refused: reported to the owner); `has_short_note` is `short_note !=
  ""`, so a whitespace-only note counts as present. Methods: `effective_turn_order(deck_default)` (own value wins),
  `is_enabled(rule)`, `hero_rules(rules) -> list[Rule]` (this hero's `HeroScope` rules, disabled ones included, in
  `rules.rule_order` = `(priority, id)`; T40 reuses `rule_order` for general rules). **`RulePair`** lives in
  `domain/rules.py`: `RulePair.of(a, b)` (or `RulePair(first=, second=)`) stores the two ids sorted, so equality and
  hash ignore order; the same id twice or a non-canonical id is refused. Status is not stored (T45).
  **Notes for later tasks:** T41's stacking fingerprint is that pair; T44 applies the deck's `RulePair` set to
  every matchup; T48 stores the pairs per deck and must drop a deleted rule from every matchup's
  `disabled_rule_ids` and every pair naming it; T42/T44: `fat_deck` has no effect in SAGE (no fat-deck path; the model
  does not know the format); T45: missing short note is `not has_short_note`, Archived = hero not legal.
  **Owner decision (2026-11-17):** a pair acknowledgment never lapses on edits (until a rule of the pair is deleted
  or the user un-acknowledges), so `RulePair` is ids only. `fingerprint_of(code, RulePair)` raises `TypeError`: T41
  builds the flag's fingerprint from the ids and exposes the `RulePair`; T44 suppresses stacking warnings only via
  the deck's `RulePair` set, never `Matchup.acknowledged_fingerprints`. **T48:** the frozensets have no stable JSON
  order (no `model_dump_json` for storage without sorted serializers; `RuleIdSet` has one); notes could in theory
  hold lone surrogates (SQLite refuses them on encode; typed UI input can't produce them). **Shared helpers**
  (`domain/rules.py`, public): `MODEL_CONFIG`, `RuleId`, `RuleIdSet`, `check_rule_id`, `check_hero_key`, `HeroKey`
  (pitchless, used by `HeroScope` and `Matchup`), `string_set`.

### T32a: Registration PDF: denser matchup grid and colour word glued to a name

- **Files:** `pkg/importers/fabrary/pdf.py`, `tests/importers/test_fabrary_pdf.py`, `docs/fabrary.md`,
  `pkg/importers/CLAUDE.md`
- **Steps:** Two failures on the owner's real exports (2026-11-17). 1. Fabrary's "denser matchup grid" option puts
  the matchup blocks in three columns, not two; the parser split matchup pages at half the page width, so every
  block broke. Find the columns from where the matchup names start (any matchup page) and support both grids;
  an unknown layout fails naming page, column and line. 2. A change line can be extracted as `-1x Avast
  Ye!(Blue)` (the colour word glued to the name): accept the colour word with or without the space.
- **Done:** `test_dense_grid`, `test_dense_grid_errors_name_the_column`, `test_more_than_three_columns_fail`,
  `test_names_off_the_grid_fail`, `test_pages_of_different_grids_fail`,
  `test_line_running_into_the_next_column_fails`, `test_two_columns_of_a_dense_grid_are_left_and_middle`,
  `test_continuation_in_the_right_column_only`, `test_colour_word_glued_to_the_name` and
  `test_glued_colour_word_and_dots_fail` pass; the standard-grid tests and fixtures are unchanged.
- **Status:** Done (2026-11-18). `pdf.py`: `_matchup_lines` now returns `(columns, name_size)`; the name size is
  found from the words first (`_name_size`, rows per page: the font of the turn order / size phrases, else the
  most common one, plus `_NAME_SIZE_STEP`); `_name_starts` takes the x where each matchup name of a page starts
  (a gap over `_COLUMN_GAP` = 10 pt in a row of names starts the next one); `_grid` merges the starts of the pages
  in order (within `_COLUMN_TOLERANCE` = 3 pt) and gives `_Grid(starts, labels)`. **Grid check** (`_grid_size`):
  the first start is the margin, and the starts must sit where an N-column grid (`_GRID_COLUMNS` = 2 or 3) puts
  them: `margin + i * (width - 2 * margin + _COLUMN_GUTTER) / N`, gutter 17 pt measured, within 3 pt; fewer
  starts than columns fit (few matchups; one start fits the 2-column grid). The page whose names break the fit
  fails ("unknown layout"), naming its starts and those of the earlier pages; a mix of standard and dense pages
  fails too. A word, dot or image belongs to the last column starting at or before its x0 (+3 pt); a line whose
  words reach past the next column's start fails at that line ("runs into the next column"); no names at all
  give one column (its lines are errors, as before). Every column has names somewhere (blocks fill rows left to
  right), so a page that only continues blocks uses the columns found on the others. Error locations:
  `_Line.column` (index, replaces `side`) and `_Line.label` from the fitted grid (`_GRID_LABELS`: "left/right
  column" or "left/middle/right column"; two dense columns are left and middle). Block order is unchanged:
  (page, top, column). Glued colour: pdf.py's own `_COLOR` / `_split_color` (`\s*` before the parenthesis;
  `PITCH_WORDS` from `text.py`); the text export keeps `split_color` (it always has the space). No card name
  contains "(" (vault 2026-11-15); 21 pitched names end in `!`, `?` or `.`. Unseen and not handled: a dense-grid
  change line too long for its 168 pt column (wrapped or overflowing; either fails loudly: a wrapped tail reads
  as a note, so the name is an unknown card; overflow runs into the next column; T32d covers it). Real exports
  (local, not committed): zyggy_dense (PDF, PDF + text) and gravy (PDF, PDF + text) import; so do the older
  exports except the Cindra PDFs alone (Living Legend, known).
  Follow-ups: T32b-T32d.

### T32b: Registration PDF without matchups keeps the split

- **Files:** `pkg/importers/fabrary/deck.py`, `pkg/changes/` (read `pkg/changes/CLAUDE.md` first), their tests
- **Steps:** Owner decision (2026-11-17): Fabrary's registration PDF can be printed without matchups; such a PDF of
  a deck that has matchups looks like a deck with no matchups. On a sync in PDF split mode INFER, a PDF with no
  matchup pages keeps the last approved split like a card-list sync, with a note saying why; a first import still
  starts everything in main.
- **Done:** a sync test (PDF without matchups, mode INFER, previous split kept, note shown) and a first-import test
  (everything in main) pass.
- **Status:** Not started.

### T32c: Export names in docs, UI and messages

- **Files:** `docs/`, `pkg/importers/`, `pkg/ui/`, their tests
- **Steps:** Owner decision (2026-11-17): Fabrary's text export is its "Copy card list" button, the PDF is "Print
  registration sheet"; the tool calls them **card list txt** and **decklist registration pdf** in docs, plan,
  test-case names, UI labels and error messages, and user-facing text names Fabrary's button so users know what to
  click. Code identifiers (`parse_text_export`, `FabraryPdfExport`, module names) stay.
- **Done:** UI labels and import error messages use the new names (tests updated); no user-facing "text export" /
  "PDF export" left.
- **Status:** Not started.

### T32d: Real registration PDF cases

- **Files:** `tests/fixtures/fabrary/cases/`, `tests/importers/test_fabrary_cases.py`
- **Steps:** Waits on the owner's re-exports. Owner decisions (2026-11-17/18): commit real exports re-exported with
  the profile name, GEM ID and pronouns blank, each with its card list txt (deck link replaced by the placeholder
  id `01ARZ3NDEKTSV4RRFFQ69G5FAV`), in `tests/fixtures/fabrary/cases/` with descriptive names; an expected-results
  file per case (hero, format, card total, matchup count, imports cleanly or the expected error); one test over
  all cases; a privacy test that fails if page 1 of a committed PDF has anything but the field labels in the
  personal area or a personal value in its metadata. Export options to cover: matchups on/off, pitch as colours
  (dots), denser matchup grid, and a dense-grid export with pitch as text whose change lines name long cards
  (e.g. Convulsions from the Bellows of Hell, Shifting Winds of the Mystic Beast: about 9 real names don't fit the
  dense grid's 168 pt column); whatever Fabrary does there is handled in T32d. Fabrary doesn't allow off-class
  cards, so the cases need several class-matching decks. Existing fixtures stay. Parser fixes found go into T32d;
  product questions become new tasks.

  **Export list (owner, 2026-11-18).** Seven decks, each with one card list txt (`<deck>.txt`); PDF names
  `<deck>_<grid>_<pitch style>.pdf`. Cards were checked against each hero's card pool (vault 2026-11-15).
  1. **Zyggy Starlight (CC)**, a copy of the owner's deck with its 22 matchups: `zyggy_standard_text.pdf`,
     `zyggy_dense_dots.pdf`, `zyggy_decklist_only.pdf`. Adds generic cards: Riches of Trōpal-Dhani (yellow, name
     image), Potion of Déjà Vu (accent), Money or Your Life? and Even Bigger Than That! (colour word glued after
     `?` / `!`), Time Flies When You're Having Fun (long), Code of Conduct: Kill or Be Killed (colon), Cure-All
     Elixir (pitchless, "white or red" column), Heart of Fyendal (Legendary). Matchups: one with no changes, all
     three turn orders, a fat deck (61+), one under 60, 3+ pages with an odd count, class / archetype / custom /
     two-hero / very long / emoji names, a long note with paragraphs, curly quotes and an emoji, a head swap, a
     removed piece, a weapon swap, and adds/cuts of the generic cards (not Riches).
  2. **Levia, Shadowborn Abomination (CC)**, new, a few matchups: `levia_dense_text.pdf`, `levia_standard_dots.pdf`.
     Soul of Existence (purple; unseen in the dots style), Levia, Redeemed (Demi-Hero), Convulsions from the Bellows
     of Hell in all three pitches (too long for the dense column), Blood Harvest (pitchless), Riches of
     Trōpal-Dhani. Matchups add and cut these, including Riches on a change line (an image on a change line is
     unseen and fails today; T32d reads it like a sheet image).
  3. **α-01, First Cogwarden (SAGE)**, new: `alpha01_standard_dots.pdf`. Hero name printed as an image (unseen),
     Evo deck equipment, Hyper Driver red and blue and no yellow cards (an empty pitch column), a few SAGE
     matchups (40 cards).
  4. **Gravy Bones, Shipwrecked Looter (CC)**, the owner's deck with its matchups: `gravy_standard_text.pdf`. The
     original `Avast Ye!(Blue)` failure on a real export, Expedition to Blackwater Strait (long), the `???`
     archetype matchup names.
  5. **Puffin, Hightail (CC)**, new, a few matchups: `puffin_standard_dots.pdf`. Adaptive Plating (zone-less
     modular, placed by the default loadout), Polly Cranka (perched, off-hand; Puffin's own card), CC Evo deck
     equipment, Hyper Driver.
  6. **Marlynn, Treasure Hunter (CC)**, new, a few matchups: `marlynn_dense_dots.pdf`. A quiver (Enchanted Quiver)
     beside a 2H bow, Goldfin Harpoon (pitchless deck card).
  7. **Zen, Tamer of Purpose (CC list; now a Living Legend)**, the owner's old list: `zen_dense_text.pdf` if it has
     matchups, else `zen_decklist_only.pdf`. Twelve Petal Kāṣāya (equipment name image; first real one) and
     Shifting Winds of the Mystic Beast (long). The PDF alone must fail asking for the card list (Living Legend);
     PDF + card list imports. Kāṣāya on a change line, if added, is the unseen image case as in Levia.

  Not buildable in Fabrary (no legal hero has both classes): Sacred Art: Immortal Lunar Shrine and `//` cards with
  two classes; unit tests and the synthetic `name_images.pdf` keep covering those shapes.
- **Done:** the cases test and the privacy test pass over every committed case.
- **Status:** Not started.

### T32e: American spelling

- **Files:** `CLAUDE.md`, `docs/`, `src/`, `tests/`, `.claude/` (skills, hooks), `_typos.toml` or the typos config
  in `pyproject.toml`
- **Steps:** Owner decision (2026-11-18): American spelling across the project (color, gray, behavior, ...). Switch
  docs, plan, user-facing messages, comments, docstrings and test names; rename code identifiers that carry a
  British spelling (e.g. `_split_color` is already American, a `colour` parameter or test name is not) only where
  the change stays inside the repo (no stored data, JSON keys or DB columns change; report any that would). Quotes
  of Fabrary's own text stay as Fabrary writes them. Add the rule to `CLAUDE.md` and, if typos can flag British
  forms (its `locale = "en-us"` setting), turn that on so new British spellings fail the hooks.
- **Done:** `uv run typos` with the American locale is clean and `uv run prek run --all-files` is green.
- **Status:** Not started.

### T33: Configuration + default configuration

- **Files:** `pkg/engine/config.py`, `tests/engine/test_config.py`
- **Steps:** 1. `Configuration(match_deck: Counter, loadout: Loadout, flags)`. 2. `default_config(decklist)`. 3.
  `available_sideboard(config, decklist)`.
  Note (2026-11-12): sideboard equipment = `decklist.side_equipment` + `DerivedLoadout.spares` (spare copies, choice
  leftovers, spare modular items); `default_config` must pass `spares` on to `available_sideboard`.
- **Done:** `test_default_config_from_decklist` passes.

### T34: General rule matching

- **Files:** `pkg/engine/matching.py`, `tests/engine/test_matching.py`
- **Steps:** `applies(rule, hero, hero_tags, hero_card)` matches on opponent tags, class/talent, or both. Owner
  decision (2026-11-14): "any of everything": a hero matches when it has ANY listed opponent tag OR ANY listed
  class/talent, and the hero's Essence counts like its own classes/talents (owner): "vs. lightning" matches a
  hero with Essence of Lightning. Use `Condition.matches(opponent_tags=..., supertypes=card.supertypes,
  essence=card.essence)` (T31). Hero rules have no condition. Test an Essence-only match.
- **Done:** `test_tag_class_and_combined_conditions` passes.

### T35: Protected set

- **Files:** `pkg/engine/protection.py`, `tests/engine/test_protection.py`
- **Steps:** 1. Collect `core` cards. 2. Add cards, zones and hand slots named by hero concrete rules or loadout
  actions (T31: `ZoneChange` its zone, `HandsChange` the hands, `ModularChange` its item). Open question for the
  owner check: a worn modular item takes whichever zone is free, so a general `ZoneChange` filling that zone could
  push it out. Does a protected modular item also protect the zone it lands in? 3. From hero tag rules, protect cut-tag cards against general cuts only and add-tag cards against general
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
  copy of the top card first. 3. Skip protected cards. 4. Report a shortfall. A `core` cut tag can't occur (T31
  refuses it).
- **Done:** `test_minus2_slow_cuts_top_two`, `test_concentrate`, `test_cycle` and `test_skip_protected` pass.

### T38: Tag add picker

- **Files:** `pkg/engine/picking.py`, `tests/engine/test_pick_add.py`
- **Steps:** Walk the sideboard ranking and, for each card cut by the same rule, prefer a same-pitch card (white is an
  ordinary pitch value). Report a shortfall.
- **Done:** `test_pitch_preference` (including a white cut) and `test_shortfall_error` pass.

### T39: Loadout change action

- **Files:** `pkg/engine/actions.py`, `tests/engine/test_actions_loadout.py`
- **Steps:** Apply T31's loadout actions; every item must be in the decklist. 1. `ZoneChange`: put the item in the
  zone, or leave it empty (`item=None`). 2. `HandsChange` states the full resulting hands setup (0-2 items, never
  "replace X with Y"): check it against card data and the hero's slots (`hero_slots`): a 2H weapon alone, a 2H bow
  plus a quiver, 1H + 1H, weapon + off-hand, a perched companion; anything else is an error flag. 3.
  `ModularChange`: wear puts the item among the modular items, placed into a free zone exactly as the default
  loadout does (`assign_modular`); no free zone gives a flag (with T42); remove takes it out.
- **Done:** `test_hands_setup_checked`, `test_empty_zone` and `test_modular_wear_needs_free_zone` pass.

### T40: Resolver orchestration

- **Files:** `pkg/engine/resolve.py`, `tests/engine/test_resolve.py`
- **Steps:** 1. Follow the spec's steps 1 to 5. 2. A general action that hits a protected item is skipped with an info
  flag naming the rule. 3. A hero concrete cut of a core card is skipped with a warning; adding copies of a core card is
  allowed. 4. Respect per-matchup disabled rules. 5. Make the function pure and deterministic. Order: each scope's
  rules by `Rule.priority`, ties by id (T31). Flags name a rule by `Rule.name` when set, else an action summary.
- **Done:** `test_resolution_order`, `test_general_skip_info_flag`, `test_core_cut_warning`,
  `test_disabled_rule_ignored` and `test_deterministic` pass.

### T41: Stacking detection

- **Files:** `pkg/engine/resolve.py`, `tests/engine/test_stacking.py`
- **Steps:** Raise a warning when two applied rules touch the same card or tag. The fingerprint is the pair of rule ids
  (`rules.RulePair`, T32; acknowledged per deck, not per matchup). `fingerprint_of(code, RulePair)` raises
  `TypeError`: build the fingerprint from the ids (`frozenset({pair.first, pair.second})`) and expose the `RulePair`
  with the flag. The message names each rule by `Rule.name` when set, else an action summary (T31).
- **Done:** `test_stacking_warning_pair_fingerprint` passes.

### T42: Matchup validation

- **Files:** `pkg/engine/validate.py`, `tests/engine/test_validate_matchup.py`
- **Steps:** 1. Match-deck size: in CC, under 60 is an error and over 60 is a warning. 2. Copy limits. 3. No count above
  the decklist count. 4. Loadout (reuse T12). 5. Legality and bans.
  Note (2026-11-11): pass the deck hero to `validate`, and apply `empty_slot_flags(loadout, pool, db, hero)` to the
  matchup loadout with pool = decklist equipment (`default_loadout` + `side_equipment`). The sideboard equipment pool
  is `side_equipment` + the default loadout's `spares` (2026-11-12), so spares can be swapped in as well.
  Note (2026-11-15, owner): include T31b's "unreleased cards" warning for the match deck and loadout
  (`formats.validate.unreleased_flag(cards, today, subject)`; a card with `release_date=None` is unreleased with
  an unknown date and is named so).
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
  changes. 2. Stacking acknowledgments are global per rule pair: the deck's set of `RulePair`s (T32), the ONLY
  way a stacking warning is suppressed; acknowledging one writes to that set, never to
  `Matchup.acknowledged_fingerprints`. Owner decision (2026-11-17): a pair acknowledgment never lapses on edits (it
  holds until a rule of the pair is deleted or the user un-acknowledges), the exception to "comes back when the
  condition changes". 3. A fat-deck marker acknowledges the over-60 warning.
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
- **Steps:** Tables for role tags, core, rankings, opponent tags, rules (the whole rule as T31's JSON), matchups,
  disabled rules, and acknowledgments (a deck-level table of stacking `RulePair`s, T32; deleting a rule also drops
  it from every matchup's disabled set and every pair naming it). No matchup-rule order table: order is
  `Rule.priority` (T31). Don't keep scope or priority in separate columns unless they are clearly derived from the
  JSON. Generate and review the migration.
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
  plus T31 loadout actions. Fabrary's `+Nx`/`-Nx` equipment and weapon lines change the matchup's equipment POOL
  (counts against main), not what is worn: Deck 1's Betsy `-1 Balance of Justice` with two heads in main means
  "wear the other head (Crown of Providence)", not "no head"; Gravy Bones' `-1 Reality Refractor` means "use Iris
  of Reality". So, per matchup: (a) build its pool: main equipment and weapons adjusted by its lines; (b) derive
  the pool's loadout as `derive_default` does (`domain/loadout.py`); where the pool holds several candidates for
  a slot, pick in this order (owner decision 2026-11-14): first the item the matchup ADDED (Oscilio keeps Crown
  of Providence and adds Crown of Reflection: Reflection is worn, whatever the default wears), then the default
  loadout's choice if it is still in the pool, else ask during the import, one question per affected matchup (a
  list like `NeedsChoice` / `NeedsHeroChoice`); (c) emit `ZoneChange` / `HandsChange` (the full hands setup) / `ModularChange` only where
  the result differs from the deck's default loadout; `ZoneChange(item=None)` only when no pool item fits that
  zone (Dash IO's `-1 Calming Gesture`). Copies for several heroes get new rule ids. A note may start with `+Nx` and then reads as a change line,
  so an unknown card in a change line may be the start of a note: say so in the error. 2. Map the matchup name to
  heroes (`docs/fabrary.md`): full hero name, else a moniker unique among format-legal heroes; anything else
  (class, archetype, custom, several heroes, or two matchups on one hero) goes into a `NeedsHeroChoice` list for
  the UI, where the user picks one or more heroes (same rules copied to each) or skips. 3. Notes go in the full
  note; turn order "Go first"/"Go second" is set, "No preference" stays unset; the short note stays empty; over
  60 cards marks the matchup fat deck.
- **Done:** `test_import_from_pdf_fixture` (Deck 1: "Aggro", "Fai and Cindra, Draconic", "Cindra First" and
  "Cindra 2nd" need a choice; check by hand which of the other 18 map directly against the pinned heroes), `test_turn_order_imported` and `test_fat_deck_marked` pass, and
  the imported matchups have status Needs attention. `test_matchup_loadout_from_pool` covers Deck 1: Betsy gets no
  head change when the default loadout already wears Crown of Providence, else a `ZoneChange` to Crown of
  Providence; Dash IO gets `ZoneChange(arms, None)`; Oscilio wears Crown of Reflection.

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
- **Steps:** Create, edit and reorder general rules for every action type (T31: concrete swap, tag swap, add/cut,
  zone, hands, modular). Reordering rewrites `Rule.priority` (the only order). Lists show `Rule.name` when set,
  else an action summary. Build values as T31's Status says (tuples, frozensets, `CardKey`s; `Rule.replace`).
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
- **Note (2026-11-15):** card data and legality now come from the vault CSV and LSS's policy pages, fetched
  together at setup (T31a/T31b). Rework this task for that before starting it: the vault "legality delta"
  plan below is obsolete.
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

### T82a: New type words and keywords without a red test run

Owner request (2026-11-17, T31b review). Today a new LSS release that brings a type word missing from
`TYPE_TAG_WORDS` (`engine/tags.py`) / `KNOWN_DROPPED_TYPES` (`tests/engine/test_inferred_tags.py`), a bold term
missing from `cards/keywords.py` (`KEYWORDS`/`NON_KEYWORDS`) or a new rarity (`KNOWN_RARITIES`) fails a slow test
until the owner classifies it by hand. Since 2026-11-17 CI has no card data (fabtcg.com refuses its runners), so
this only shows up when the owner fetches locally and runs the suite.

- **Files (guess):** `pkg/cards/keywords.py`, `pkg/cards/mapping.py`, `pkg/engine/tags.py` (inferred tags),
  `pkg/cards/update.py` (T82), `scripts/fetch_cards.py`, `tests/cards/`, `docs/card_data.md`
- **Steps:** 1. When card data is fetched (or a card-db update is checked, T82), collect the unknown type words,
  bold terms and rarities with the cards they appear on. 2. Classify each by a default the owner picks (below)
  so the data loads and the app works. 3. Record them where the owner can review and confirm or reclassify them;
  confirmed ones join the committed vocabularies. 4. Replace the failing slow tests with whatever the owner
  wants a local test run to do about unreviewed terms.
- **Done:** a fixture CSV with a made-up type word, bold term and rarity loads, the terms are classified by the
  default and listed for review (`test_unknown_terms_classified_and_listed`), and a local test run follows the
  owner's choice.
- **Open questions for the owner before starting:**
  - Default for an unknown bold term: keyword (`Card.keywords`, so tags and rules see it) or ignored until
    reviewed? The same for an unknown type word: type tag or dropped?
  - Does a new keyword or type become an inferred tag (`kw:` / type tags, T28) right away, or only once reviewed?
  - A new rarity: SAGE legal or not until reviewed?
  - Where does the owner review them: a list in the app (card-db update screen, T88), a report from the fetch
    script, or a file to edit?
  - There is no CI signal now (CI has no card data); a new term shows up when the owner fetches locally and runs
    the suite. Should that local run still fail on unreviewed terms, only warn, or stay silent (relying on the
    review list)?
  - Are confirmed classifications still committed to `cards/keywords.py` and friends, or kept in local data?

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

### T85a: PDF-only import of a Living Legend's deck

Owner decision (2026-11-17, T31b): a PDF alone takes the deck format from the hero's legality, so a Living
Legend's deck (legal in no format, e.g. Cindra since 2026-11) fails with "import the deck's text export too",
for new decks and syncs alike (spec, "PDF only"). Let it go through instead.

- **Files (guess):** `pkg/importers/fabrary/deck.py` (format inference), `pkg/importers/__init__.py`
  (`parse_inputs`), `pkg/changes/sync.py`, `pkg/ui/flow.py`, `pkg/ui/screens/importing.py`, `docs/spec.md`,
  `tests/importers/`, `tests/changes/`, `tests/ui/`
- **Steps:** 1. When the hero is legal in no format, don't fail: return "format unknown" with the reason (a
  Living Legend, or legal nowhere). 2. Syncing into an existing deck uses that deck's format. 3. A new deck asks
  the user for the format (CC or SAGE), as a choice in the import flow; the matchup then archives as usual
  (T85). 4. Update the spec's "PDF only" paragraph.
- **Done:** `test_pdf_only_living_legend_deck_asks_for_the_format` (new deck: the choice is asked; sync: the
  saved deck's format is used) passes, with the real Cindra PDF fixture on the real card data.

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
  "always goes first" and the deck default is second, or the reverse. Note: opponent tags are stored exactly as
  typed (T30), so decide with the owner whether matching "always goes first" is exact or folds case and spacing.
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
- **Import from a Fabrary link** (T14, 2026-11-12; owner request 2026-11-15): paste a deck link and load the deck
  with its exact main/side split and all matchups (notes, turn order, per-matchup counts) from Fabrary's GraphQL
  API (`getDeck`, `docs/fabrary.md` "API"), replacing re-pasted exports and the split inference. The API answers
  only browser traffic from fabrary.net; a 2026-11-15 probe with browser headers was stopped by Claude Code's
  permission check as unauthorized access, so feasibility is untested. Owner plan: ask Fabrary for API access
  after all development milestones (M1-M6) are done, then schedule this. Until then: exports only. Alternative
  if access is refused: import a `getDeck` response the user saves from the browser devtools (holds user ids:
  read, never stored). Use a real test deck only outside the repo (fixtures keep the placeholder id).

---

## Verification (end to end)

- `uv run prek run --all-files` and `uv run pytest --cov` (including `-m slow`) are green after each milestone.
- After M3: import a real deck, build three matchups, export both PDF modes, and check them by eye.
- After M5: run the main→side move scenario from T87 and check that the Preserve result keeps the PDF byte-identical in
  its matchup content.
