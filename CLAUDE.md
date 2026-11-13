# CLAUDE.md

FaB Sideboard Companion: a companion tool for Flesh and Blood decks built on Fabrary. It stores sideboard
plans as **rules** (intent), re-resolves them against the current decklist whenever it changes, and prints
tournament-ready matchup notes as a PDF. `spec.md` is the product spec; `plan.md` is the task-by-task plan
(milestones M1–M6). Read the relevant spec section before implementing a feature.

**Progress tracking:** `plan.md` has a "Next up" line near the top and a `- **Status:**` line on each finished
task. When asked to "do the next item", start from "Next up". When a task is finished, set its status to
`Done (YYYY-MM-DD)` with notes later tasks need (names chosen, deviations from the plan), and advance "Next up".

## Stack

- Python 3.14, src layout: `src/fab_sideboard_companion/`
- Code style: ruff with `select = ['ALL']`, line length 88, double quotes (config in `pyproject.toml`).
- Engine is a standalone library; Streamlit UI (`ui` extra) and Jinja2 + WeasyPrint PDF (`pdf` extra) sit on top.
  The UI reads and edits the library; the PDF renderer only reads resolved matchups.
- Storage: SQLite via SQLModel, schema changes via Alembic migrations (`store/migrations/`) from day one.
- Import: Fabrary's text export (name, format, decklist, optional link) and/or PDF export (decklist + matchups),
  never its API (`docs/fabrary.md`).
  HTTP: httpx, only in the card-data fetch scripts. Card data: pinned flesh-and-blood-cards data set in `data/cards/`.
- Validation of external data (parsed Fabrary exports, card DB JSON): pydantic, so format changes fail loudly at import.
- Tests: pytest, saved Fabrary exports in `tests/fixtures/fabrary/`, hypothesis, syrupy (pytest-recording is set up
  with record mode `none` but unused).

## Package layout (`src/fab_sideboard_companion/`)

| Subpackage   | Responsibility                                                         |
|--------------|------------------------------------------------------------------------|
| `domain`     | Core value objects and enums (CardKey, Card, Format, Pitch, ...)       |
| `cards`      | Pinned card database: raw schema, mapping to domain, loading           |
| `formats`    | Format rules (CC, SAGE): sizes, copy limits, legality                  |
| `importers`  | Fabrary text/PDF export parsing, main/side inference (keep isolated)   |
| `engine`     | Tags, rules, resolution, validation, flags                             |
| `changes`    | Sync/card-DB update review: Follow/Preserve, breaks and fixes          |
| `store`      | SQLModel tables, persistence, Alembic migrations                       |
| `pdf`        | HTML templates + WeasyPrint rendering                                  |
| `ui`         | Streamlit app                                                          |

Tests mirror this layout under `tests/`.

## Mandatory steps (not optional)

After creating/modifying Python files:
1. Lint and format with `uv run ruff check --fix .` and `uv run ruff format .` Don't use another linter or formatter, fix all errors, no `# noqa` or `# noqa r` unless user prescribed.
2. Type check with `uv run pyrefly check` Don't use another type checker, fix ALL errors, no `# pyrefly: ignore` unless user prescribed.
3. Test with 'uv run pytest' Write new tests for new behavior and regression tests for bug fixes. Investigate failing tests and fix the ones that are failing because of an architectural change.
4. After every major change, update the project documentation. Update `README.md` if public APIs, setup steps, or project structure change. Update `CLAUDE.md` by adding any new rules, patterns, gotchas, or common errors to the "Architectural rules and gotchas" section. This file must not grow over 200 lines, revise if necessary.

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
- `uv run pytest` — full test suite; `uv run pytest --cov` for coverage (target ≥ 85%)
- `uv run pytest -m "not slow" -x -q` — fast tests (what the pre-commit hook runs)
- `uv run ruff check --fix .` / `uv run ruff format .` — lint / format
- `uv run pyrefly check` — type check
- `uv run typos` — spell check
- `uv run prek run --all-files` — all hooks (same as CI)
- `uv run alembic revision --autogenerate -m "<msg>"` / `uv run alembic upgrade head` — migrations

## Domain essentials (from spec.md)

- **Formats:** each deck has exactly one. CC: decklist ≤ 80, match deck ≥ 60 (over 60 only in fat-deck
  matchups), ≤ 3 copies. SAGE: decklist ≤ 55, match deck exactly 40, ≤ 2 copies. Legendary: 1 copy everywhere.
- **Card identity is name + pitch.** Pitchless cards use `Pitch.WHITE` (0), never `None`; it is falsy, so never
  write `if pitch:`. Pitch 4 (purple) exists for one card. Copy limits, tags, rules and counts all
  use this key.
- **Counting:** hero, tokens and non-playable entries (macros, events, placeholders, empty type line: `Card.is_non_deck`) never count. Decklist totals include deck cards, equipment, weapons and
  Demi-Heroes. Match-deck counts include deck cards only (incl. Mechanologist action equipment and cards that
  flip into a Demi-Hero); not equipment/weapons in zones, Demi-Heroes, hero or tokens.
- **Deck equipment:** equipment that is also Action or Instant (Mechanologist Evo cards) is a deck card
  (`Card.is_deck_equipment`), never loadout equipment. Quivers use `HandUse.QUIVER`. Perched companions
  (`Perched` keyword + a hand use: `Polly Cranka`, `Sticky Fingers`) are allies but loadout equipment
  (`Card.is_perched`, part of `is_equipment`): they fill the off-hand slot and never count in the match deck.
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
  from hero names and Specialization keywords in the card set) needs that moniker too. Hero deckbuilding text: only Emperor's (red only)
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
  the pinned card data fails the import. Order: parse (T19) → pick target (T26: open deck / link match only when
  unambiguous, e.g. not when the open deck has a different link; else the user's "new deck" / "update deck X"
  choice) → build. The updated or new deck takes the export's link; any other holder loses it (noted). A PDF
  sync re-infers the split as staged changes and never re-imports matchups.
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
  stub and `jq` is not installed, so neither may be used in hooks. Edits get ruff fix+format, leftover lint
  errors come back as hook feedback; Stop runs pyrefly once (honours `stop_hook_active`, no loops). Hooks that run
  project tools must set `cwd` to `CLAUDE_PROJECT_DIR`: the session's cwd may be outside the project.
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
- Fabrary text parser (`importers/fabrary/text.py`) is pure; callers must also run `check_cards(export, db)` for
  unknown names and no-color lines on pitched-only cards. Duplicate lines merge with a warning.
- Fabrary PDF parser (`importers/fabrary/pdf.py`) is pure on extracted words (`parse_pdf_pages`; build `PdfWord`s in
  tests). Its "white or red" column (`SheetColumn.WHITE_OR_RED`) needs card data to pick the pitch. Never read or
  quote page-1 text above the equipment table (personal fields); `read_pdf_pages` output must not be stored.
  Sheet names: only " / " splits a Demi-Hero ("X // Y" is one card); "..." means maybe cut (`truncated`). The
  purple card is listed in the blue column: `PURPLE_CARD_NAMES` in `pdf.py` maps it to `Pitch.PURPLE`.
- Fabrary exports to a deck: `importers/fabrary/deck.py` `deck_from_exports(db, text=, pdf=, previous=)` ->
  `ImportedDeck`; errors are `FabraryDeckError(.errors)`. With both exports the text decklist is used and the PDF
  only for its matchups (caller ran `compare_decklists` and `check_cards`). Cut sheet names never prefix-match a
  back face. Every test that loads the pinned card DB (`pinned_card_db` fixture) is marked slow.
- Import facade (`importers/__init__.py`): `parse_exports`/`parse_inputs` then `build_deck(db, parsed, previous)`; all
  failures are `ImportFailed` (alias of `ImportFailedError`) whose `.problems` keep line/page/matchup locations.
  Exports that differ stop the import; `previous` is used only without a PDF. Don't keep `read_pdf_pages` output.
  `parse_exports` ends with a dry build, so input errors fail at parse and `build_deck` only on `previous`.
- Store tables (`store/models.py`) use default table names (`deck`, `deckversion`, `deckversioncard`; an explicit
  `__tablename__` fails pyrefly). Pitch is an int 0-4 NOT NULL with a CHECK, enums are VARCHAR + CHECK of the
  values, timestamps use `UtcDateTime` (naive datetimes rejected). `metadata.naming_convention` names every
  constraint (give uq/ck a short name, the table is prefixed); batch migrations need names. Alembic autogenerate
  does not compare check constraints: an enum value change needs a hand-written batch migration recreating the named check.
  SQLite enforces foreign keys only with `PRAGMA foreign_keys=ON`. JSON columns (`default_loadout_choice`) are not
  change-tracked: assign a fresh `encode_choice(...)`, never edit in place. UNIQUE is checked per statement and
  the unit of work updates in PK order: moving a Fabrary link between decks = clear the holder, `session.flush()`,
  then set it, in one transaction.
- DB access (`store/db.py`): path = argument > `FAB_SIDEBOARD_DB` > `platformdirs` user data dir `library.db`. An
  autouse fixture in `tests/conftest.py` points the env var at a tmp file: never touch the user folder. `get_engine`
  caches one engine per path (`dispose_engines()` before deleting/replacing a file on Windows), `foreign_keys=ON`.
  Migrations use `get_migration_engine`: driver autocommit + explicit `BEGIN` (pysqlite commits each DDL otherwise),
  `transactional_ddl=True` (no `begin_transaction()`: all pending migrations are one transaction), FKs OFF, `foreign_key_check` before commit. `upgrade_database(path)` backs up (`<db>.<UTC>.bak`) only when a
  file exists and is not at head; a failure restores the backup and raises `DatabaseUpgradeError` (`.backup`); an
  unknown revision raises `DatabaseTooNewError`. `env.py` rejects `-x`/`sqlalchemy.url`, renders app types as
  `sa.String(n)`/`sa.DateTime()` (`render_item`); run ruff on a new revision (import order).
  After a successful upgrade `_prune_backups` keeps the 5 newest `<db>.<stamp>[-N].bak` (`KEEP_BACKUPS`); never after a failure.
- Migrations: new one = change models, then with `FAB_SIDEBOARD_DB` at a scratch file run `uv run alembic revision --autogenerate -m "<msg>" --rev-id 000N`, rename the file to `000N_<slug>.py` (the ini template adds a date), hand-check it (check constraints are not autogenerated), ruff it. `tests/store/test_migrations.py` guards upgrade/downgrade, empty `compare_metadata`, check constraints and `create_all` equal to head.
