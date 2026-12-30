# fab_sideboard_companion

Companion tool for Flesh and Blood decks built on Fabrary: stores sideboard plans as rules, re-resolves
them when the decklist changes, and prints matchup notes as a PDF. See `docs/spec.md`; work is tracked in GitHub issues.

Testers install the released wheel with one command (`docs/install.md`). This file is for developers.

**Where files live** (`paths.py`): in a checkout the card data is `data/cards`, the legality overrides
`data/legality_overrides.toml` and the Pango libraries `.tools/`; installed, they are in the user data folder
(`FAB_SIDEBOARD_HOME` names another root with `data/` and `.tools/` below it). The deck database is in the user data
folder in both cases. **Release:** `just build-wheel` builds the web app and a wheel with it (`dist/*.whl`, checked by
`scripts/check_wheel.py`); a tag `vX.Y.Z` equal to the `pyproject.toml` version runs `.github/workflows/release.yml`,
which attaches the wheel to a GitHub release. The `wheel` CI job builds, checks, installs and starts it on every PR.
`fab-sideboard` (`cli/`) is the installed command: it starts the app, `fetch-cards`, `setup-pdf` and `version`.
The card data download and the Pango install live in `fetch/` (HTTP only there and in `scripts/`); the app runs
them in process and reports their progress (`GET /api/card-data/progress`), the web app's first start shows it.

## Setup

Dev commands are `just` recipes (`justfile`; `just` alone lists them). Get `just` with `uv tool install rust-just`
(or `winget install Casey.Just`, `brew install just`, your package manager). Recipes take the options of the
script behind them (`just fetch-cards --full-products`, `just render-pdfs --out out`); on Windows they run in
PowerShell, so no Unix shell is needed. An argument with spaces needs its own inner quotes
(`just test -k '"a or b"'`). `just` 1.47 or newer is required.

```sh
just setup   # uv sync --all-extras, then fetch-cards
```

The card data (`just fetch-cards`, or `uv run fab-sideboard fetch-cards`): vault CSV, ~34 MB, plus legality lists; gitignored.

The card data is Legend Story Studios' official card vault CSV ("Download Card Data" on cardvault.fabtcg.com).
The URLs always serve the latest data, so nothing is pinned: each download becomes a version
`vault-YYYY-MM-DD-<first 8 hex of the SHA-256 of its SHA256SUMS>` in `data/cards/<version>/` (`SHA256SUMS`
is checked on every load), and `data/cards/VERSION` (local, not committed) names the one in use; `data/cards/unreviewed_terms.txt` lists terms
not reviewed yet (`docs/card_data.md`). Run the
script again (or use the app's "Update card data" button) to update; identical data keeps its version and older
version folders are kept. After a fetch the script applies the data to every deck and prints a summary (`--db PATH`
picks the library, `--no-apply` only downloads; exit 3: fetched, decks not updated). The app also applies it at start.
`docs/card_data.md` describes the data. Fast tests do not need the download; slow
tests use it when it is there and skip without it (`FAB_REQUIRE_CARD_DATA=1` makes them fail instead). CI has
no card data: fabtcg.com refuses GitHub's runners (403), so the real-data tests run only locally (owner decision).

The same run builds legality: it reads Legend Story Studios' card legality policy and special use promos pages on
fabtcg.com (with a browser User-Agent: the site refuses plain clients) and the vault's products list (release dates:
all of about 68 pages at first, then only changes, cached in `data/cards/products.json`; `--full-products`), and saves the parsed lists as `legality.json` next to the CSV (covered by
`SHA256SUMS`). `cards/legality.py` applies the rules: CC is every card except young heroes, Living Legend heroes and
their signature weapons and special use promos; SAGE needs a common, rare, basic or token printing and young heroes;
LL all but young heroes and promos; bans and benched heroes make cards "legal but banned"; LL also restricts (1 copy).
Code exceptions (owner decision): Pit-Fighter, Adjudicator and Merchant heroes and some promos are legal nowhere. Unreleased
cards are legal; deck validation warns about them until their release date (`validate_deck(..., today=...)`). Any
failure (a site down, a page section missing, a listed name that matches no card) fails the fetch and keeps the data
already on disk. A local `data/legality_overrides.toml` wins over the built legality. Details: `docs/card_data.md`.

Card names a Fabrary PDF prints as images (letters its font lacks, such as "ō") are read with Tesseract
OCR: `tesserocr` is a core dependency (its wheels bundle Tesseract; about 57 MB installed on Windows),
and the model `src/fab_sideboard_companion/importers/fabrary/ocr/eng.traineddata` (tessdata_fast 4.1.0, Apache-2.0, 4 MB) is committed and
pinned by `src/fab_sideboard_companion/importers/fabrary/ocr/model.sha256`, checked before every use. To restore it:
`just fetch-ocr-model`.

PDF rendering (WeasyPrint, `pdf` extra) needs the Pango libraries. On Windows install them once (the installed app's
Print page does it with a button):

```sh
just setup-pango   # --dir PATH (new or empty, or made by the script), --force to reinstall
```

The script downloads a pinned portable MSYS2 base archive from repo.msys2.org, checks its SHA-256, unpacks it into
the git-ignored `.tools/msys64/`, updates it and installs `mingw-w64-ucrt-x86_64-pango`; nothing is installed
system-wide. `pdf.native.configure_weasyprint()` (call it before every `import weasyprint`) sets
`WEASYPRINT_DLL_DIRECTORIES` to the first `.tools/msys64/ucrt64/bin` above the package that holds the Pango DLL and
puts that folder first on the process's `PATH` (else another program's `harfbuzz.dll` there is loaded and rendering
crashes). A variable that is already set is kept, and its folders go on `PATH` the same way. Worktrees under the
checkout share its install. Linux (and CI) use the apt packages in
`.github/workflows/ci.yml`; macOS uses Homebrew's (`brew install pango`; `configure_weasyprint` adds its library folders to
`DYLD_FALLBACK_LIBRARY_PATH`, not tested by the agents). The full test suite renders a
PDF, so it needs Pango. Parallel runs and `py-check` (one command checks a worktree): `docs/testing.md`.

The screenshots for the agent UI check need a browser, also installed once:

```sh
just install-browser   # --force to reinstall
```

It is a Chromium headless shell pinned by the locked Playwright version (a dev dependency), not the system browser,
about 300 MB in the main checkout's git-ignored `.tools/ms-playwright/`, which worktrees share
(`PLAYWRIGHT_BROWSERS_PATH`, when set, names another folder). CI's `browser` job installs the same browser for the one browser test (`tests/browser`, `just test-browser`).
Running it and writing its step files: `docs/ui_check.md`.

## Updating tools and dependencies (owner)

```sh
just update   # --bump-requires-python, --skip-self, --skip-web (scripts/update.py)
```

Updates `uv` itself (a warning only if a package manager owns it), the uv-managed Pythons, pins `.python-version` to
the newest stable CPython installed, runs `uv lock --upgrade`, raises each plain `>=` constraint in `pyproject.toml`
(dependencies, extras, groups) to the locked version and syncs with `--all-extras`. Exact `==` pins, ranges with an
upper bound and the project's own extras are left alone, so move those by hand. It then raises the exact versions
in `web/package.json` within their major version (for `0.x`, the minor) and refreshes `web/package-lock.json`; newer
major versions are only listed, to move by hand. `--skip-web` skips this, as does a missing npm. `--bump-requires-python` also sets
`requires-python` to the pinned version (`ruff` `target-version` and `pyrefly` `python-version` stay). Every run sets
the workflows' `UV_PYTHON` to the `requires-python` floor, so CI and the release use the lowest supported Python. It
never commits: review `git diff`, run `just test-full` and `npm --prefix web run check`, then commit. On Windows uv cannot replace the Python that is running
it, so `just update` starts the script under an installed Python (3.11 or newer) outside uv's folder, never
from `.venv`: without one, install it first.

## Pull requests from forks

CI runs on `pull_request` with read-only access and no secrets; no workflow uses `pull_request_target`. The Merge
workflow (`workflow_run`, write access) only merges a pull request whose head repository is this one, so a fork's
pull request is never auto-merged; the owner merges it by hand. `test_workflow_files.py` fails if either changes.
Owner setting (Settings > Actions > General): "Approval for running fork pull request workflows from contributors" is
"Require approval for all external contributors", "Workflow permissions" stay read-only and "Allow GitHub Actions to
create and approve pull requests" stays off.

## Matchup sheets (`pdf/`)

`pdf.sheet.build_sheets(results, deck_default=, cards=, stat_tags=(), names=None)` turns `engine.deck_resolution`
results (`resolve_deck` of `load_inputs`) into one `MatchupSheet` per printed matchup, sorted by its printed `hero`
(`names`, a `domain.hero_names.HeroNamer`, labels it; without one the full name). `stat_tags` (`load_stat_tags`) fills
`MatchupSheet.stats` with one `TagStat` per tag: match-deck copies and percent, or for arcane barrier and spellvoid the
equipped loadout's total (`domain.loadout_totals.loadout_total`). Every matchup prints except an archived one; a hero
not legal, banned or gone from the card data prints with its Error.
Equipment lines follow `domain.loadout_order.loadout_order`, the one sort key for listing equipment and weapons.
`pdf.settings.PdfSettings.defaults()` gives the default settings (page size, columns, margins, font size, fields, pitch
style, marker, footer). `PdfSettings.layout_json()` is the saved form of a layout (every field);
`PdfSettings.from_layout_json(text)` reads it back (without pitch and marker with their defaults), and
`pdf.settings.load_layout` gives the defaults for `None` or invalid text. `pitch` is a `PdfPitch` (words, dots or
number).
`pdf.render.make_pdf(sheets, settings, PrintInfo(deck_name, hero, printed))` is the print step: a
`SheetPdf` (`pdf`, `page_count`) at `settings.font_pt`, laid out once, twice when a matchup is longer than a column.
Below it: `long_matchups` (the matchups longer than a column, which may split) and `render_html(..., long=)`. Everything
that lays out needs Pango; `render_html` does not. `pdf.render.load_weasyprint()` loads WeasyPrint and raises `OSError`
when Pango can't be loaded.
The app's export goes through `services` (`export_view`, `export_pdf`, the `pdf_settings` services, `stats_view`,
`add_stat_tag`/`remove_stat_tag`/`move_stat_tag`; view model `services/views/export_views.py`).

To check the layout by eye, render a made-up plan for a fixture deck, pitch as words, dots and numbers (needs the card data):

```sh
just render-pdfs   # out/words.pdf, out/dots.pdf, out/number.pdf; --out PATH
```

## Database

Decks live in one SQLite file, `library.db`, in the OS user data folder (on Windows
`%LOCALAPPDATA%\fab-sideboard-companion\library.db`). Set `FAB_SIDEBOARD_DB` to another file to override it
(`get_engine(path)` overrides both). `store.db.open_library()` creates a new file from the models (`store/models.py`);
a file that holds nothing at all counts as new. Any other file opens when it has every table and column of the models
(extra ones are ignored), else it is refused with `LibraryFileError` and left unchanged. The one exception: a library
that lacks only tables of `store.db.ADDED_TABLES` gets those, empty, in one transaction (no backup copy). When it can't
be written it is refused until that worked once.
Code reads and writes decks and their versions through `store.repo` (functions take a session; the caller commits).
Imports and syncs go through `changes`: the caller names a `sync_target.SyncTarget` (a saved deck or `NEW_DECK`), then
`sync_stage.stage_sync` (nothing saved; returns a `StagedSync`; `fmt=` answers a `FormatNeededError`;
`changes.deck_edit` stages a deck page edit as a plain `StagedChange`), then `sync_confirm.confirm_sync` (caller's
transaction). `store.repo.delete_deck` deletes a deck with everything stored for it; deck ids are never reused.
`changes.review.submit_sync` saves a sync at once or as a pending review (`open_review`, `review_apply.apply_review`; the web app's `Review` screen shows a pending review).
An import with an inferred split carries an `UnsidedReport` (`ExportFacts.unsided`, `Confirmed.unsided`): main deck
cards no Fabrary matchup mentions. `changes.unsided.current_report` reads it against the deck as it is now.
New card data goes through `changes.card_update`: `apply_card_data(session, cards, load_old=..., today=...)` moves
every deck, `pending_summary`/`dismiss_summary` hold it (the app drops an unflagged one), `summary_lines` is its text.

There are no migrations: a change to the models must keep the files that exist working.

- A new table: add its name to `ADDED_TABLES`, and freeze the new schema as a second fixture beside
  `library_combined_tags.sql`.
- A new column: existing files lack it and are refused.
- A looser model (a column made nullable, a UNIQUE or CHECK constraint dropped or widened, a new enum value): the file
  opens, but writing the new values fails.
- A stricter model, or a changed `ON DELETE`: existing files don't get it.

- A new inferred-tag prefix (`domain.tags.PREFIXES`): a deck whose stored role or combined tag starts with it can't be
  read any more. `card-role:` came without a step for that, because no stored tag used it (owner decision).

Each of these but the new table needs a step that updates the files, or migrations again. A new `NOT NULL` column then
needs a server default, or older versions of the app can't write to the updated file. A table or a nullable column can
be removed from the models alone. A `NOT NULL` column without a default can't: inserts into existing files would fail,
so keep writing it (`PendingReviewRow.at`). `test_the_models_fit_an_existing_library` (`tests/store/test_db.py`) guards
the columns and constraints against the frozen schema of existing files. It can't see a changed JSON format
(`RULE_JSON_VERSION`, stored review stages, `FORMULA_JSON_VERSION`): convert those on load.

An older version of the app still opens a library with added tables. It keeps the combined tags' formulas, but its next
tag edit or sync of a deck drops them from the statistic list and forgets the order of their cards.

App-wide settings live in the same file (`appsetting` table, `store.repo`): whether
unreleased heroes are listed (`get_`/`set_show_unreleased`, on by default), the pitch count flag
(`get_`/`set_pitch_warning`, `domain.pitch_warning`), hero aliases (`get_`/`set_hero_aliases`,
`domain.hero_names`) and the PDF layout (`get_`/`set_`/`delete_pdf_layout`, text from `PdfSettings.layout_json`).

A deck's sideboard plan is read and written through `store.plans` (same conventions as `store.repo`), as domain
values: `load_tags`/`save_tags` (`DeckTags`: role and combined tags, core lock, rankings, opponent tags; a combined tag
is a `domain.tag_formula.TagFormula`, evaluated by `DeckTags.tags_for`), `rename_combined_tag` (formulas, ranking, rules
and statistic list) and `delete_combined_tag` (refused while a formula or rule uses it), `load_stat_tags`/
`save_stat_tags` (the match-deck statistic tags in order; helpers in `domain.tag_stats`), `save_rule`/
`delete_rule`/`list_rules` (`Rule`, by priority), `add_rule_last`/`reorder_rules` (new rules go last; reorder
rewrites `Rule.priority` of a whole scope), `rename_opponent_tag` (tags and rules in one
transaction), `create_matchup`/`save_matchup`/`get_matchup`/`list_matchups`/
`delete_matchup` (`Matchup`, one per plan: `Matchup.key` is a `PlanKey` of hero, kind and variant name) and `load_pair_acks`/`acknowledge_pair`/`withdraw_pair`
(acknowledged stacking `RulePair`s). Deleting a rule drops it from every matchup's disabled set and every pair.
`engine.deck_resolution` resolves in-memory `DeckInputs` (`resolve_deck`, `resolve_deck_matchup`; no session) into
`MatchupResult`s (configuration, open flags, status, synced tags). `store.resolution` (read only) loads them with
`load_inputs` (any card data); `resolve_matchup(session, deck_id, plan, cards, today=...)` and `resolve_all` (by plan)
also resolve, with the card data of the deck's `card_db_version`. A loadout that needs a choice raises
`LoadoutChoiceNeededError`. `not_started(session, deck_id, cards)` lists the heroes legal in the deck's format
that have no matchup; `current_tags` returns the stored tags with rankings synced to a decklist. Stored cards the
card data can't read are left out (`store.repo.load_latest`) and flagged (`deck_checks` for the deck's own flags).

`changes.matchup_lifecycle` suggests archiving (`archive_suggestions`, `archive_illegal`), restores on a card data
update (`sync_archive`; archives too only with `repo.get_auto_archive`), creates matchups (`create_matchups`, `create_variant`).
`changes.matchup_assign.assign_matchup` picks the hero, class or tag of a matchup imported without one.

The Fabrary matchup import goes through `changes.matchup_inbox`: `hold(session, deck, matchups)` keeps a PDF's
resolved matchups (`matchup_import.pdf_matchups`) in `store/fabrary_inbox.py` until `release_held` may import them
(no pending review, no open loadout pick; `services.release_waiting` also runs it at app start) and returns an
`AutoImportResult`. `changes.matchup_import.import_matchups(session, cards, deck, matchups)` writes every matchup and
its rule in the caller's transaction: a name with no single plan gets a name target (`domain.targets.name_target`,
no hero yet). Errors are `MatchupImportError` (`.problems`). Lines that don't fit import as far as possible with
warnings (`Matchup.import_warnings`); every imported matchup keeps its Fabrary name (`Matchup.fabrary_name`).

## Scoring set (`importers/scoring/`)

A private folder of real decks and their plans, which the suggested sideboard plans (`docs/spec.md`) are scored on. It is
`scoring-set` in the OS user data folder, also in a checkout; `FAB_SIDEBOARD_SCORING` names another folder (one of
its own, not the user data folder or a repo). A new set gets a `.gitignore` that keeps git away from it.
`manifest.json` lists the decks (hero, format, date, source, card data version); each has a `deck-NNNN.json` with its
zones, how its split was found and its matchups (`schema.py`).

No file ever holds a deck link or id, a deck, author or matchup name, a note or a registration pdf's personal data. A
matchup whose name isn't clearly one opponent is left out. Decks of one author may share an `author_key`, a hash whose
salt is `scoring-salt` in the user data folder, outside the set. Main equipment that competes for a slot and that no plan
moves is listed as `unknown_equipment`: the export doesn't tell whether it is worn or in the sideboard.

`just crawl-fabrary watch` fills it with public Fabrary decks (`docs/fabrary.md` "Collecting public decks").

```python
import datetime as dt
from pathlib import Path

from fab_sideboard_companion.cards.database import CardDatabase, installed_version
from fab_sideboard_companion.importers import parse_exports
from fab_sideboard_companion.importers.scoring.exports import read_exports
from fab_sideboard_companion.importers.scoring.folder import add_deck, load_set
from fab_sideboard_companion.importers.scoring.guide import read_guide
from fab_sideboard_companion.importers.scoring.schema import SourceKind

cards = CardDatabase.load(installed_version())
exports = parse_exports(cards, pdf=Path("deck.pdf"))
# Add fmt=Format.CC when the pdf leaves the format open.
deck = read_exports(cards, exports, updated=dt.date(2026, 1, 5))
add_deck(cards, deck, SourceKind.OWN)
# The text format is described in guide.py.
guide = read_guide(cards, Path("guide.txt").read_text(encoding="utf-8"))
add_deck(cards, guide, SourceKind.GUIDE)

loaded = load_set(cards)
# The notes may name people: never store or log them.
print(deck.notes, guide.notes, loaded.problems)
for each in loaded.decks:
    print(each.entry, each.decklist, each.deck.split, *each.deck.matchups, sep="\n")
```

Save it as a file outside the repo and run it with `uv run python <file>`. A deck that can't be loaded (such as a name
the card data doesn't know) is reported in `problems`, and the others load.

**Scoring generators.** A generator of sideboard plans is an `engine.plan_generator.PlanGenerator`: a deck, a format and
an opponent in, a `GeneratedPlan` out, each line labeled with its rule family. `just score-plans` runs the baselines
(`importers/scoring/baselines.py`: change nothing, a random sideboard card, what most similar decks do) over the set
and writes a Markdown `report-<generator>` per generator into its folder; a new generator joins `BASELINES`. It needs the
card data. A report has the precision and recall of the cards in and out (overall, per rule family, hero and matchup)
and the player's swaps no family explains. Card roles (`card-role:` tags,
`score.ROLE_PREFIXES`) are scored too.

Decks whose split isn't exact are left out and counted (`--all-splits` uses them). About a fifth of the set is held back
(`parts.py`): all decks of one author and hero are in the same part, and it doesn't change as decks are added. Tune only
on the default report; `--held-back` is for final scores. A generator that learns from decks gets only those of
the tuning part, never the scored deck or its author's other decks of the hero.

## Rules engine (`engine/`)

`engine.config`: `Configuration(match_deck, loadout, flags)` (immutable, hashable; change it with `with_match_deck`,
`with_loadout`, `with_flags`), `default_config(decklist, derived)`, `available_sideboard(config, decklist)` (deck cards
as counts) and `ActionContext` (decklist, card data, deck tags,
protected sets, rule id and label). A rule is a list of add/remove `Line`s (`domain.rules`); `domain.rule_pairs`
(`check_pairs`, `split_lines`) says which lines are deck lines and which are equipment swaps, `domain.loadout_pairs`
turns a loadout difference into swaps. `engine.actions.apply_deck_lines(config, lines, ctx)` applies card and tag lines
(walk rules in `engine.pickers`), `engine.loadout_actions.apply_swaps(config, swaps, ctx)` a rule's equipment swaps
(checked with `loadout.validate`; one by one, or all at once when they only fit together). Lines are
checked before they are applied; a shortfall or refusal adds an
`action.not_fully_applied` Error flag. A swap taking a zone always applies: a worn modular item moves to another free
zone or drops out with a `loadout.modular_dropped` Warning.

`engine.matching`: `applies(rule, hero, hero_tags, hero_card)` and `applicable_rules(rules, matchup, tags, cards)`
(the enabled general rules matching the hero and the enabled hero rules, each in priority order), `rule_label(rule)`
(the name, else a summary of the lines; flags use it) and `protected_set(hero_rules, tags, cards)` (a `ProtectedSet` of cards,
zones, hands and modular items general rules must leave alone; `core` protects against cuts only).
`engine.resolve`: `resolve_traced(start, ResolveInputs(decklist, cards, tags, rules, matchup))` runs the general rules,
then the hero rules, from the default configuration, and returns the state after each phase.
A general rule with a deck line on a protected card is skipped whole with an Info `resolve.protected_skip` flag (a
swap on a protected item, as a pair); a hero rule that cuts a core card has its deck lines skipped with a
`resolve.core_cut_skipped` Warning. It also returns an `AppliedRule`
(touched cards and tags) per applied rule; `engine.stacking.stacking_flags(applied)` gives one `resolve.stacking` Warning
per pair of rules touching the same card or tag (fingerprint: the two rule ids; `StackingFlag` carries the `RulePair`).
`engine.validate`: `validate_matchup(config, default, ValidationInputs(decklist, cards, fmt, today, pitch_warning))`
adds step 5's flags (`matchup.*` codes: match-deck size, over the decklist, an enabled color's count changed by its
threshold; plus the deck-level copy, legality, unreleased and loadout checks), replacing the start configuration's
empty-slot warnings; `resolve` does not call it. `formats.validate.legality_reason(card, fmt)` says why a card is
not legal or banned (else None); `hero_legality_flag` makes it, for the opponent hero, a `matchup.hero_not_legal` Error.
`engine.matchup`: `resolve_matchup(start, inputs, fmt=, today=, pitch_warning=)` runs steps 1 to 5 (resolve, validate,
stacking and hero legality flags) and returns a `ResolvedMatchup`. `open_flags(resolved, matchup, pair_acks)`
applies acknowledgments (fingerprints; the fat-deck marker for the over-60 warning; the deck's `RulePair` set for
stacking only) and `matchup_status(...)` gives `MatchupStatus.READY` (no open flag; the note never matters) or
`NEEDS_ATTENTION`.

`domain.opponent_profiles`: `load_opponent_profiles()` reads the shipped `opponent_profiles.toml` (how to add a hero
is at its top) and `.profile(fmt, hero_name)` returns a `HeroProfile`, empty for a hero without an entry. A bad file
raises `OpponentProfileError`. Nothing in the app reads it yet.

## Running the app

```sh
just run              # builds the web app, then http://127.0.0.1:8000; add --test-db or --review-db, --port N
just run-test-db      # the same on a throwaway database
just dev-web --test-db  # http://127.0.0.1:5173, reloading on every edit
```

With `--test-db` the app runs on a new, empty database in a temp folder, made once per app start and shared by every
tab; a banner on every page says so. It wins over `FAB_SIDEBOARD_DB`, never reads or changes your deck library, and its
temp folder is deleted when the app stops. A killed run leaves its `fab-sideboard-test-db-*` folder behind; the next
`--test-db` start removes such folders when they hold only the test database's own files and no running app is using
them. Any other argument stops the app with a message.

`--review-db` is for the owner's review of a branch (`pr-flow review`). It starts on a copy of your database
(`FAB_SIDEBOARD_DB` or the default file, read-only) in the same kind of temp folder, with
a banner saying so. It uses an empty test database, with a note in the banner, when the branch changes database code
(`DATABASE_CODE_PATHS` in `services/review_db.py`, compared with `origin/main`, uncommitted files included), git can't
compare, or your database is missing, can't be copied or the branch can't open it. A killed run leaves a folder
holding a copy of your data until the next start removes it. Agent checks never use it.

It needs the downloaded card data (`scripts/fetch_cards.py`, see Setup) and opens the database above (set
`FAB_SIDEBOARD_DB` to try it on a scratch file). A library that can't be opened or missing card data is shown instead
of the app.
Its first page is the drop box: Fabrary's card list txt (pasted or as a `.txt` file), its decklist registration pdf,
or both, 2 MB each at most. A deck's pages are Deck (decklist, split, default loadout, tags), Matchups (the list, the
plan editor, the all-matchups grid, shared rules) and Print (settings, preview, download); "Update from Fabrary" and
the change review work on the open deck.

The app sits on `src/fab_sideboard_companion/services/` (thin calls, one database session each, re-exported by the
package) and, in `services/views/`, their view models: plain data and plain text. The React app in `web/` (TypeScript,
Vite, Mantine, TanStack Query and Router) reaches them only through the API. It needs Node.js 22 or newer; the
recipes (`scripts/web.py`) install its packages when the lockfile changed. `just build-web` builds it into `web/dist`,
which the API serves at every address outside `/api`; `just test-web` checks it and `just format-web` formats it. Its
API client (`web/src/client`) is generated from the API's OpenAPI document (`web/openapi.json`): after a change to the
API run `just web-client` and commit both.

### Running the API

```sh
just run-api            # the API alone, as last built
```

The web app's HTTP API (`src/fab_sideboard_companion/api/`: FastAPI routes and schemas over `services`) takes
`--test-db` and `--review-db`, listens on this machine only and answers only requests for
`127.0.0.1` or `localhost`. Its OpenAPI document is `/api/openapi.json`; `/api/status` names the database and
reports a startup problem (database, card data) instead of stopping. Imports and edits in progress are
kept in memory by id for 24 hours since their last use: a restart loses them.

The routes, with what each takes and answers, are in `web/openapi.json` (the text comes from the route functions in
`api/*_routes.py`). What holds across them:

- **Answers:** an edit of a plan, the shared rules, the grid, a review or a draft answers with the fresh page, list or
  grid. The deck's own fields, its tags and the dismissals answer 204.
- **Drafts:** a deck edit, an update from Fabrary and a suggestion preview live in the drafts store
  (`services/drafts.py`) and are named by their `draft` id; nothing is saved before their `save`, `confirm` or `apply`.
  A deck edit's draft goes when it is back to the saved deck. A draft that expired or belongs to another deck is a 404.
- **Reviews:** saving a deck edit or an update from Fabrary that would change a matchup leaves the deck's review pending
  (stored with the deck). Edits of plans, shared rules and shared swaps apply at once.
- **Errors** (`api/errors.py`, one shape): something missing is a 404, a refused edit a 422 with its reason, a deck whose
  list can't be read (`deck_unreadable`) or a call that no longer fits the stored data a 409, a startup problem a 503.
  A deck edit or update of a deck that changed since is a 422 (`deck_changed`). The card data update and the About
  dialog work without a ready library.
- **Other sites:** a writing call whose `Origin` is not `127.0.0.1` or `localhost` gets a 403 `foreign_origin`.

## Credits

The equipment and weapon icons come from [game-icons.net](https://game-icons.net) under
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), not this project's MIT license. Icons made by Lorc,
Delapouite, Sbed, Zajkonur, Skoll and John Colburn. The files in `src/fab_sideboard_companion/domain/icon_art/` are
unchanged but renamed (`ATTRIBUTION.md` there names each original and its artist, `LICENSE.txt` the license); the app
and the PDF draw them in the text color. The app's About dialog shows the same credit.

The hero art (a face portrait on every matchup, the art behind the deck banner) is downloaded with the card data and
served by `api/hero_art_routes.py`; the app's About dialog credits it. How it is fetched, cropped and checked:
`docs/card_data.md`, "Hero art".
