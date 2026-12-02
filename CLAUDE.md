# CLAUDE.md

FaB Sideboard Companion: a companion tool for Flesh and Blood decks built on Fabrary. It stores sideboard
plans as **rules** (intent), re-resolves them against the current decklist whenever it changes, and prints
tournament-ready matchup notes as a PDF. `docs/spec.md` is the product spec.

## Workflow

Work is tracked in GitHub issues, one worktree, PR and session per issue (`/clear` in between). The main session
plans, codes and ships the issue (`/issue-work`); fresh `reviewer` subagents (`.claude/agents/`) review its plan
(larger issues only) and its branch. Plans and reviews live in `.claude/plans/`, UI mockups in `.claude/mockups/`
(both local only). `.claude/scripts/usage.py` reports past sessions' token use.
Milestones M2–M6 group the open issues; issues without a milestone are unscheduled ideas.
Each issue is labeled `merge:auto` (squash-merged by `.claude/scripts/pr_flow.py ship` once the local full suite
passes; it doesn't wait for CI, and `pr_flow.py sweep` reports main's CI) or `merge:manual` (the owner reviews and
merges). For `merge:auto` UI or PDF changes, the session checks them against the approved mockup and records it with
`pr_flow.py checked` (`ship` merges them only with a record for the PR's head), else they are relabeled
`merge:manual` (`/pr-creation`, no-mockup cases too; the screenshots come from `pr_flow.py check`,
`docs/ui_check.md`).

## Stack

- Engine is a standalone library; Streamlit UI (`ui` extra) and Jinja2 + WeasyPrint PDF (`pdf` extra) sit on top
  and depend on it, never the other way round. The PDF renderer only reads resolved matchups.
- Which subpackage may import which is the layer table in `tests/test_layering.py`; a new subpackage must be added.
- WeasyPrint's Pango on Windows comes from `scripts/setup_pango.py` in `.tools/` (found by `pdf/native.py`); the full
  suite needs it.
- The agent UI check's browser is Playwright's Chromium, put in `.tools/` by `scripts/ui_screenshots.py install`.
- Storage: SQLite via SQLModel; schema changes only via Alembic migrations (`store/migrations/`).
- Import: Fabrary's text and/or decklist registration pdf, never its API (`docs/fabrary.md`). HTTP (httpx) only in the fetch
  scripts (`scripts/`), with a plain client User-Agent or a browser.
- Card data: the official card vault CSV, downloaded at setup into `data/cards/<version>/` (not committed);
  legality built at setup from LSS's policy pages (`legality.json` beside the CSV); OCR (tesserocr) model pinned
  in `data/ocr/` (`importers/CLAUDE.md`).
- External data (parsed exports, the card CSV, legality JSON) is validated with pydantic so format changes fail
  loudly.
- American spelling everywhere (typos enforces it with `locale = "en-us"`); quotes of card data and Fabrary text keep
  their own spelling (add the word to `[default.extend-words]` in `_typos.toml`).

## Mandatory steps after changing Python files

1. Lint and types: a Claude hook ruff-fixes and formats every edited file; the commit hook (prek) runs ruff, pyrefly,
   typos and the fast tests. Fix every error they report; never `--no-verify`. No `# noqa` or
   `# pyrefly: ignore` unless the user prescribes it.
2. While coding, test only what changed: run `uv run python scripts/check.py` (`docs/testing.md`). It applies the
   mapping: `pkg/<pkg>/<mod>.py` maps to `tests/<pkg>/test_<mod>*.py`, plus added or changed test files and tests
   importing a changed module, slow ones included. Pick tests by hand for files it lists under "no tests for". New
   behavior gets tests, bug fixes get regression tests.
3. Once per issue, before the push, with the card data installed (`scripts/fetch_cards.py`; CI can't fetch it, see
   below): the full suite, as `pr_flow.py ship` / `test` runs it (or `scripts/check.py --full`):
   `FAB_REQUIRE_CARD_DATA=1 uv run pytest -m "slow or not slow" -n auto` (missing data fails, not skips). CI runs
   everything else on push, on 3.15.2.
4. Update docs after major changes: `docs/README.md` for public APIs/setup/structure; new rules and gotchas go below or
   in the subsystem's `CLAUDE.md`. Keep all of these files under 200 lines.

## Package management

- Never pip (use `uv add`) or bare python/pytest/ruff/pyrefly/mutmut/prek; always `uv run <tool>`.
- `.claude/hooks/enforce_uv.py` blocks any shell segment starting with one of those tools, even inside quotes,
  heredocs and `bash -c`. A commit message line starting with "pytest" is blocked too: reword it or write the
  message to a file and use `git commit -F <file>`.

## Commands

- `uv run python scripts/check.py` — ruff, pyrefly, typos and the tests for the changed files (`--full`: everything)
- `uv run pytest -m "slow or not slow" -n auto` — full suite, in parallel (pytest-xdist); `--cov` for coverage
  (target ≥ 85%); `uv run pytest -m "not slow" -x -q` — fast tests (the pre-commit hook, serial)
- `uv run typos` — spell check; `uv run prek run --all-files` — all hooks (same as CI)
- `uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py` — the app (DB: `FAB_SIDEBOARD_DB`);
  `-- --test-db` uses a fresh, empty temp database per start

## Domain essentials (from docs/spec.md)

- **Formats:** each deck has exactly one. CC: decklist ≤ 80, match deck ≥ 60 (over 60 only in fat-deck
  matchups), ≤ 3 copies. SAGE: decklist ≤ 55, match deck exactly 40, ≤ 2 copies. LL: the CC limits; restricted: 1 per name. Legendary:
  1 copy everywhere. Fat-deck logic asks `FormatRules.allows_fat_deck`, never the format.
- **Card identity is name + pitch.** Pitchless cards use `Pitch.WHITE` (0), never `None`; it is falsy, so never
  write `if pitch:`. Pitch 4 (purple) exists for one card. Copy limits, tags, rules and counts all use this key.
- **Counting:** hero, tokens and non-playable entries (`Card.is_non_deck`) never count. Decklist totals include deck
  cards, equipment, weapons and Demi-Heroes. Match-deck counts include deck cards only (incl. Mechanologist action
  equipment and cards that flip into a Demi-Hero).
- **Deck equipment:** equipment that is also Action or Instant (`Card.is_deck_equipment`) is a deck card, never
  loadout. Perched companions (`Card.is_perched`) are loadout equipment in the off-hand slot. Back faces
  (`Card.is_back_face`) never count, are not sideboardable and are not loadout cards.
- **Loadout:** head, chest, arms, legs, two hands (2H fills both; one quiver may sit beside a 2H bow); zone-less
  Modular equipment takes a free zone. Checks take the hero (`domain/hero_slots.py`). `DerivedLoadout.spares` count
  as sideboard equipment. A zone change pushes a worn modular item to another free zone, or drops it with a Warning
  when none is free; a protected modular item does not protect its zone. Details: `domain/loadout.py`.
- **Card pool (`formats/validate.py`):** a card's classes + talents must fit the hero's (plus Essence); generic fits
  anyone; hybrids need one side; Specializations and hero-naming type lines need the hero's moniker. Classes and
  talents come from the fixed `CLASSES`/`TALENTS` lists in `domain/cards.py`. Of hero deckbuilding text only
  Emperor's is applied (`domain/hero_restrictions.py`).
- **Store intent, compute results:** rules are the source of truth; resolved configurations are regenerated on
  demand, never persisted as truth. Nothing stored points at a specific deck version.
- **Resolution order:** default config → protected set (`core`, cards/slots named by hero-specific rules, tag
  rankings used by hero-specific tag rules) → general rules by priority (skips on protected items get an info flag)
  → hero-specific rules by priority → validate and attach flags. Every action is checked before it is applied;
  nothing is undone later. Resolution is deterministic.
- **Flags:** Error blocks Ready; Warning blocks Ready until acknowledged; Info never blocks.
- **Matchup status:** Ready / Needs attention / Archived. Never delete a matchup automatically.
- **Change handling (M5):** syncs are staged and reviewed by outcome; matchups keep using the last approved state
  until the review is done. Card-DB updates apply to every deck at once, with no review (#80).

## Architectural rules and gotchas

- **Subsystem gotchas** live in `src/fab_sideboard_companion/{importers,store,changes,ui}/CLAUDE.md`. Read the one
  for a subsystem before changing it OR its tests (they don't load for `tests/` edits on their own). New subsystem
  gotchas go there.
- **Fabrary:** the importer stays in `importers/fabrary/` and fails with a clear message naming the line or page.
  Exports merge main and sideboard; the split is inferred from the PDF matchups and confirmed by the user
  (`docs/fabrary.md`).
- **Privacy:** decklist registration pdfs hold personal data on page 1 (name, GEM ID, pronouns): never store or commit it.
  Fixtures (`tests/fixtures/fabrary/`, `-text`) are redacted and use the placeholder id
  `01ARZ3NDEKTSV4RRFFQ69G5FAV`, never real deck links or ids. Never commit captures.
- **Deck identity** is the tool's own deck id; `Deck.fabrary_link` is optional and may be shared by several decks (owner 2026-11-21), never asked
  for; `Deck.fabrary_name` is Fabrary's name for the deck, separate from the own `name`, which a sync never changes.
  Text and decklist registration pdfs given together must agree or the import stops. A card missing from the card data fails
  the import; names match exactly, else loosely when unique (`CardDatabase.by_name`/`find`). Target pick
  and sync: `changes/CLAUDE.md`.
- **Card data** comes only from the card vault CSV (`scripts/fetch_cards.py`, version
  `vault-YYYY-MM-DD-<8 hex>`); never edit it by hand. Legality corrections go in the local, gitignored `data/legality_overrides.toml`
  (`docs/card_data.md`), loaded only by the app and the fetch script via
  `cards.overrides.load_default_overrides()`; an autouse fixture isolates tests from it.
  `CardDatabase.load` checks it against its local `SHA256SUMS`. Types come from the type line, keywords from the
  bold text terms (`cards/keywords.py`: a new bold term or type word fails a slow test; the owner decides).
  Legality and bans are decided by `cards/legality.py` from the policy pages and product release dates that
  `fetch_cards.py` saves as `legality.json` (covered by `SHA256SUMS`); a page name that matches no card raises
  `LegalityError`. Real-data slow tests check invariants, never exact counts (the data changes), and use
  the session fixtures `pinned_card_db`, `downloaded_raw_cards` or `downloaded_hero_texts` (`tests/conftest.py`: the
  CSV is read once;
  `tests/factories.no_card_data()` when the download is missing: a skip, a failure with `FAB_REQUIRE_CARD_DATA=1`).
  CI can't fetch the card data (fabtcg.com answers 403), so the real-data tests run only locally (owner,
  2026-11-17). Pinned files are `-text` in `.gitattributes` (autocrlf would break their hashes). CSV quirks:
  `docs/card_data.md`.
- Render matchup sheets with `pdf.render.render_sheets` (two passes): WeasyPrint's `break-inside: avoid` moves a
  matchup longer than a column to the next column, so `long_matchups` finds those first and only they may split in
  place (owner's mockup).
- Scripts in `scripts/` are type-checked and import-tested like code.
- Every new test folder needs an `__init__.py` with a docstring (ruff D104). Annotation-only imports go under
  `if TYPE_CHECKING:` (ruff TC003; safe, 3.15 annotations are lazy).
- Hero text that changes deckbuilding or slots lives in small tables (`domain/hero_restrictions.py`,
  `domain/hero_slots.py`; loadout totals: `domain/loadout_totals.py`) with a slow test checking the phrase in the
  downloaded card data. Crouching Tiger is Ephemeral: use Goldfin Harpoon as the pitchless deck card in tests.
- **Claude hooks / status line** (`.claude/hooks/*.py`, `.claude/statusline.py`, `.claude/scripts/`; tests in
  `tests/hooks/`): stdlib only, run via `uv run --no-project`; no `python3` (Store stub) or `jq`. Set `cwd` to
  `CLAUDE_PROJECT_DIR` (it may be unset for the status line: fall back to `git rev-parse --show-toplevel`). Read and
  write UTF-8 explicitly (`encoding="utf-8"`, `sys.stderr.buffer`): the Windows locale is cp1252. Payload fields may
  be missing. No Stop hook: pyrefly runs at commit (prek) in the right worktree.
  `guard_worktree_cd.py` blocks `cd` into a worktree in the main session (subagents, payload `agent_id`, exempt).
  `ruff_after_edit.py` ruff-fixes and formats every edited project file (leftover errors come back as feedback), but
  neither fixes nor reports the whole-file rules F401, F821 and F841 (the next planned edit usually resolves them; an
  import added before its use stays; a `# noqa: F401` would show as RUF100). `scripts/check.py` and prek still fail
  on them.
- The user's DB is never touched by tests: an autouse fixture points `FAB_SIDEBOARD_DB` at a tmp file.
