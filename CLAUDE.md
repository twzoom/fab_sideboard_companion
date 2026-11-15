# CLAUDE.md

FaB Sideboard Companion: a companion tool for Flesh and Blood decks built on Fabrary. It stores sideboard
plans as **rules** (intent), re-resolves them against the current decklist whenever it changes, and prints
tournament-ready matchup notes as a PDF. `spec.md` is the product spec; `plan.md` is the task-by-task plan (milestones
M1–M6). Read the relevant spec section before implementing a feature.

**Progress tracking:** `plan.md` has a "Next up" line near the top and a `- **Status:**` line on each finished
task. When asked to "do the next item", start from "Next up". When a task is finished, set its status to
`Done (YYYY-MM-DD)` with notes later tasks need (names chosen, deviations from the plan), and advance "Next up".

## Stack

- Engine is a standalone library; Streamlit UI (`ui` extra) and Jinja2 + WeasyPrint PDF (`pdf` extra) sit on top.
  The UI reads and edits the library; the PDF renderer only reads resolved matchups.
- Storage: SQLite via SQLModel, schema changes via Alembic migrations (`store/migrations/`) from day one.
- Import: Fabrary's text export (name, format, decklist, optional link) and/or PDF export (decklist + matchups),
  never its API (`docs/fabrary.md`).
  HTTP: httpx, only in the fetch scripts (`scripts/`: card data, legality, OCR model), with a plain client
  User-Agent, never a browser's. Card data: pinned
  flesh-and-blood-cards data set in `data/cards/`.
  OCR (PDF names printed as images): tesserocr + pinned model in `data/ocr/` (`importers/CLAUDE.md`).
- Validation of external data (parsed Fabrary exports, card DB JSON): pydantic, so format changes fail loudly at import.

Tests mirror the package layout under `tests/`.

## Mandatory steps (not optional)

After creating/modifying Python files:

1. Lint and format with `uv run ruff check --fix .` and `uv run ruff format .` Don't use another linter or formatter,
   fix all errors, no `# noqa` or `# noqa r` unless user prescribed.
2. Type check with `uv run pyrefly check` Don't use another type checker, fix ALL errors, no `# pyrefly: ignore` unless
   user prescribed.
3. Test only what you changed while coding: `src/fab_sideboard_companion/<pkg>/<mod>.py` maps to
   `tests/<pkg>/test_<mod>*.py`; also run test files you added or changed and tests that import a changed module
   (grep), with slow ones included, e.g.
   `uv run pytest tests/store/test_deck.py tests/domain -m "slow or not slow" -q`. Write new tests for new
   behavior and regression tests for bug fixes. Investigate failing tests and fix the ones that fail because of an
   architectural change. Run the FULL suite (`uv run pytest -m "slow or not slow"`) and the oldest-Python run (see
   gotchas) once, right before the final commit of a round/task, not after every change.
4. After every major change, update the project documentation. Update `README.md` if public APIs, setup steps, or
   project structure change. Update `CLAUDE.md` by adding any new rules, patterns, gotchas, or common errors to the
   "Architectural rules and gotchas" section (subsystem-specific ones go in that subsystem's `CLAUDE.md`, e.g. `store/`,
   `importers/`). This file must not grow over 200 lines, revise if necessary.

## Package management

- Never use pip, pip install, or bare python/pytest/ruff/pyrefly/mutmut/prek
- `.claude/hooks/enforce_uv.py` blocks any Bash/PowerShell segment (split on `&&`, `||`, `;`, `|`, newline,
  `(`, `)`, backtick, braces; ignoring quotes) whose program is one of those tools (path, `.exe` and version
  suffixes stripped: `python3.14`, `pythonw`, `pip3.x`, `py`), or is `uv pip` / pip via `uv run`, `uvx`,
  `uv tool run` (incl. `python -m pip`; use `uv add`). It looks past wrappers (`env`,
  `time`, `xargs`, `sudo`, `nohup`, `exec`, `&`, `Start-Process`) and into `bash/sh -c`, `powershell -c`,
  `cmd /c`. Tests: `tests/hooks/`. Quoted text gets split too: a commit message
  or heredoc line starting with `pytest`/`ruff`/... or `"a; python b"` is blocked. Reword so no line or
  segment starts with a tool name (e.g. "Run pytest" instead of "pytest"), or write the text to a file first
  and pass it with `git commit -F <file>`.

## Commands

- `uv sync --all-extras` — install everything (core, pdf, ui, dev group)
- `uv run pytest` — full suite (once, before the final commit; add `-m "slow or not slow"` for slow tests); `uv run pytest --cov` for coverage (target ≥ 85%)
- `uv run pytest -m "not slow" -x -q` — fast tests (what the pre-commit hook runs)
- `uv run typos` — spell check
- `uv run prek run --all-files` — all hooks (same as CI)
- `uv run alembic revision --autogenerate -m "<msg>"` / `uv run alembic upgrade head` — migrations
- `uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py` — the app (DB: `FAB_SIDEBOARD_DB`); add
  `-- --test-db` for a fresh, empty temp database per app start (the real one is never touched)

## Domain essentials (from spec.md)

- **Formats:** each deck has exactly one. CC: decklist ≤ 80, match deck ≥ 60 (over 60 only in fat-deck
  matchups), ≤ 3 copies. SAGE: decklist ≤ 55, match deck exactly 40, ≤ 2 copies. Legendary: 1 copy everywhere.
- **Card identity is name + pitch.** Pitchless cards use `Pitch.WHITE` (0), never `None`; it is falsy, so never
  write `if pitch:`. Pitch 4 (purple) exists for one card. Copy limits, tags, rules and counts all
  use this key.
- **Counting:** hero, tokens and non-playable entries (macros, events, placeholders, empty type line:
  `Card.is_non_deck`) never count. Decklist totals include deck cards, equipment, weapons and
  Demi-Heroes. Match-deck counts include deck cards only (incl. Mechanologist action equipment and cards that
  flip into a Demi-Hero); not equipment/weapons in zones, Demi-Heroes, hero or tokens.
- **Deck equipment:** equipment that is also Action or Instant (Mechanologist Evo cards) is a deck card
  (`Card.is_deck_equipment`), never loadout equipment. Quivers use `HandUse.QUIVER`. Perched companions (`Perched`
  keyword + a hand use: `Polly Cranka`, `Sticky Fingers`) are allies but loadout equipment (`Card.is_perched`, part of
  `is_equipment`): they fill the off-hand slot and never count in the match deck.
- **Back faces** of double-faced cards are mapped (`Card.is_back_face`) but never count, are not sideboardable
  and are not loadout cards; `is_demi_hero` still holds (Teklovossen). Classes/talents come from the fixed
  `CLASSES`/`TALENTS` lists in `cards/mapping.py`.
- **Loadout zones:** head, chest, arms, legs, two hand slots (2H weapon fills both; one quiver may sit beside a
  2H bow). Zone-less Modular equipment (`Adaptive Plating`) takes a free zone (`domain/loadout.py`). Loadout
  checks take the hero: `HERO_SLOT_EXCEPTIONS` (`domain/hero_slots.py`: Kayo 1 weapon zone, Bolfar no weapons;
  slow test checks the text). An empty slot an available card could legally fill is a `loadout.empty_slot` warning.
  A zone `assign_modular` fills is never "empty". A stale default-loadout choice is ignored when nothing of it
  is left or the main equipment (after trimming) no longer overflows (`derive_default`). A forced selection (copies of
  one key, a bow with 2 quivers) is applied without a choice or flag; the rest is `DerivedLoadout.spares`, which
  count as sideboard equipment: pool = `DeckList.side_equipment` + `spares`. Heroes that fit none still get asked.
- **Store intent, compute results:** rules are the source of truth; resolved configurations are regenerated on
  demand and never persisted as truth. Nothing stored points at a specific deck version.
- **Resolution order:** default config → collect protected set (`core`, cards/slots named by hero-specific
  rules, tag rankings used by hero-specific tag rules) → general rules by priority (skips on protected items
  get an info flag) → hero-specific rules by priority → validate and attach flags. Every action is checked
  before being applied; nothing is undone later. Resolution must be deterministic.
- **Card pool (T11, `formats/validate.py`):** a card's classes + talents must be a subset of the hero's (plus the
  hero's Essence); generic cards fit anyone; a hybrid card (`A / B`) needs one side; `[X] Specialization` needs hero
  moniker X; a type line naming a hero moniker (`Scurv Companion`, `Arakni Mentor`: `Card.named_heroes`, monikers
  from hero names and Specialization keywords in the card set) needs that moniker too. Hero deckbuilding text: only
  Emperor's (red only)
  is applied (`domain/hero_restrictions.py`); Shiyana, Brutus, ... are not.
- **Flags:** Error blocks Ready; Warning blocks Ready until acknowledged; Info never blocks.
- **Matchup status:** Ready / Needs attention / Archived. Never delete a matchup automatically.
- **Change handling (M5):** syncs and card-DB updates are staged and reviewed by outcome; matchups keep using the
  last approved state until the review is done.

## Architectural rules and gotchas

- Keep the Fabrary importer in one small package (`importers/fabrary/`); it must fail with a clear message naming
  the line or page. Fabrary's API firewalls non-browser clients: don't call it or imitate a browser. Exports merge
  main and sideboard, so the split is inferred from the PDF matchups and confirmed by the user (`docs/fabrary.md`).
  PDF exports hold personal data on page 1 (name, GEM ID, pronouns): never store it, and commit only redacted fixtures.
- Deck identity is the tool's own deck id. `Deck.fabrary_link` is optional (nullable, unique when set), stored when
  a text export has it, never asked for (no `MissingDeckLink`). Import takes text, PDF or both (by content); both
  must agree (`compare_decklists`) or the import stops. PDF only: format from the hero's `Card.legality` ignoring
  bans (legal in neither/both: fail), name = hero; white-or-red = the one non-token version. A card missing from
  the pinned card data fails the import. Order: parse (T19) → pick target (T26b: the deck holding the link, or
  only "new deck" if its hero differs; else the user's "new deck" / same-hero deck choice; open deck preselects) →
  build. The updated or new deck takes the export's link; any other holder loses it (noted). A PDF sync follows
  the deck's `pdf_split_mode` (infer: staged moves; keep: like a text sync) and never re-imports matchups.
- Card data comes only from the pinned card database; never edit card data by hand (except a documented
  override file for missing SAGE legality). `CardDatabase.load` checks card.json against
  `data/cards/card.sha256` (the only copy of the hash; `fetch_cards.py` reads it); `from_path` does not.
- Legality/bans come from the pinned card vault snapshot (`cards/legality.py`, hash-checked on load), not the
  community flags; match vault cards by `vault_key` (normalized name + pitch), never by slug. `.gitattributes`
  marks the snapshot `-text`: autocrlf would change its bytes and break the pinned hash. `CardDatabase.load`
  rejects a snapshot whose `community_version` differs from the card data: bump both together.
- The engine must not depend on `ui` or `pdf`; those depend on the engine.
- card.json quirks (full list in `docs/card_data.md`): every scalar is a string, no pitch is `""`;
  `cc_legal` ignores bans and Living Legend (check `cc_banned`/`cc_living_legend` too); back faces of
  double-faced cards are separate entries. Scripts in `scripts/` are type-checked and import-tested like code.
- Every new test folder needs an `__init__.py` with a docstring (`tests` is a package; ruff D104). Imports used
  only in annotations go under `if TYPE_CHECKING:` (ruff TC003), which is safe because 3.14 annotations are lazy.
- Claude hooks (`.claude/hooks/*.py`) run via `uv run --no-project`: `python3` here is the Microsoft Store
  stub and `jq` is not installed, so neither may be used in hooks. Edits to project files only (others are
  skipped) get ruff fix+format, leftover lint errors come back as hook feedback; Stop runs pyrefly once (honours
  `stop_hook_active`, no loops). Hooks that run project
  tools must set `cwd` to `CLAUDE_PROJECT_DIR`: the session's cwd may be outside the project. Hooks decode
  stdin and tool output as UTF-8 explicitly (`encoding="utf-8"`, never `text=True`) and write stderr as UTF-8
  bytes (`sys.stderr.buffer`), as does `.claude/statusline.py`: the Windows locale is cp1252.
- Status line: `.claude/statusline.py` (stdlib only, tests in `tests/hooks/`). Its command falls back to
  `git rev-parse --show-toplevel` because `CLAUDE_PROJECT_DIR` may be unset. Most payload fields can be missing
  or null (`rate_limits` comes only after the first response), so each segment is dropped when its data is missing.
- CPython < 3.14.7 bug: a `frozen=True, slots=True` dataclass's generated `__setattr__` raises `TypeError` (not
  `AttributeError`) when assigning a non-field name such as a property. For a frozen dataclass whose immutability is
  tested on non-field names (properties), don't use `slots=True` (see `DeckList`); slots also break zero-arg
  `super()`/`__class__` in its methods on < 3.14.7. CI also runs 3.14.0; locally:
  `uv run --isolated --python 3.14.0 --all-extras pytest -m "slow or not slow" -q -p no:cacheprovider`.
- Hero text that changes deckbuilding or slots lives in small explicit tables (`domain/hero_restrictions.py`,
  `domain/hero_slots.py`) with a slow test checking the phrase against pinned `card.json`. Crouching Tiger is
  Ephemeral: use Goldfin Harpoon as the pitchless deck card in tests.
- Fabrary fixtures (`tests/fixtures/fabrary/`) hold no real deck links or ids (placeholder only) and no personal
  data (PDF name/GEM ID/pronoun fields blank); the folder is `-text` in `.gitattributes`. Never commit captures.
- Subsystem gotchas live next to the code and load only there. Read them before changing the subsystem OR its
  tests (they don't load for `tests/` edits on their own): `src/fab_sideboard_companion/importers/CLAUDE.md`
  (Fabrary parsers, deck building, import facade), `src/fab_sideboard_companion/store/CLAUDE.md` (tables,
  DB access, upgrades/backups, migrations), `src/fab_sideboard_companion/changes/CLAUDE.md` (decklist diff,
  sync service) and `src/fab_sideboard_companion/ui/CLAUDE.md` (Streamlit app: services door, escaping with
  `unsafe_allow_html`, pitch dots, theme, `screens/` not `pages/`, AppTest). New subsystem gotchas go there.
- The user's DB is never touched by tests: an autouse fixture points `FAB_SIDEBOARD_DB` at a tmp file.
