# CLAUDE.md

FaB Sideboard Companion: a companion tool for Flesh and Blood decks built on Fabrary. It stores sideboard plans as
**rules** (intent), re-resolves them against the current decklist, and prints matchup notes as a PDF.
`docs/spec.md` is the product spec; `docs/README.md` covers APIs, setup and structure.

## Workflow

One GitHub issue, worktree, PR and session per issue (`/clear` in between): `/py-flow:issue-work`, then
`/py-flow:pr-creation` (new issues: `/py-flow:issue-creation`). Fresh `py-flow:reviewer`s review plans and branches;
plans, reviews and mockups live in `.claude/plans/` and `.claude/mockups/` (local only). Workflow rules:
`.claude/workflow.md`. Issues are labeled `merge:auto` (`pr-flow ship` squash-merges after the local full suite; UI/PDF
changes also need a `pr-flow checked` record, else relabeled) or `merge:manual` (the owner merges). `pr-flow sweep`
reports new merges' CI. `pr-flow` and `py-check` come with the `py-flow` plugin (`.claude/settings.json`).

## Rules

- **Python changes:** tests run once per stage, ruff has one job per layer (`docs/testing.md`): a Claude hook ruff-fixes
  and formats each edit; prek (commit) enforces ruff, pyrefly, typos, no tests; CI runs per PR. Never `--no-verify`;
  no `# noqa` or `# pyrefly: ignore` unless the owner prescribes it. While coding run `py-check`; once per issue,
  before the push, the full suite with card data (`pr-flow ship` / `test` or `py-check --full`). New behavior gets
  tests, bug fixes regression tests. Keep docs and `CLAUDE.md` files under 75 lines.
- **uv only:** never pip or bare python/pytest/ruff/pyrefly/prek; the plugin's `enforce_uv` hook blocks any shell
  segment starting with one, even in quotes or heredocs. So a commit message line starting with "pytest" is blocked:
  write the message to a file and use `git commit -F <file>`.
- **Layers:** the engine is a standalone library; the Streamlit UI and the WeasyPrint PDF sit on top and never the
  other way round (`tests/test_layering.py`: add every new subpackage). The PDF renderer only reads resolved matchups.
- **Storage:** SQLite via SQLModel; schema changes only via Alembic migrations (`store/migrations/`). Store intent,
  compute results: rules are the truth, resolved configurations are never persisted, nothing stored points at a deck
  version.
- **Spelling:** American; quotes of card data and Fabrary text keep theirs (add the word to `_typos.toml`).
- **Tests:** every new test folder needs an `__init__.py` with a docstring (ruff D104); annotation-only imports go
  under `if TYPE_CHECKING:`. Test modules never import each other (shared code: `*_helpers.py`). Scripts in
  `scripts/` are checked like code. An autouse fixture points `FAB_SIDEBOARD_DB` at a tmp file, so the user's DB is
  never touched. Crouching Tiger is Ephemeral: use Goldfin Harpoon as the pitchless deck card.
- **Traps** go in comments or docstrings next to the code they are about (test traps: the folder's `__init__.py`,
  conftest or helpers), never in a subsystem `CLAUDE.md`. Read those docstrings before changing a subsystem or its
  tests. Docstrings are brief Google style; no dates or issue numbers.

## Domain essentials (details in docs/spec.md)

- **Card identity is name + pitch.** Pitchless cards use `Pitch.WHITE` (0), never `None`; it is falsy, so never write
  `if pitch:`. Copy limits, tags, rules and counts all use this key.
- **Counting:** hero, tokens, `Card.is_non_deck` and back faces never count. Deck equipment
  (`Card.is_deck_equipment`) is a deck card, never loadout. Fat-deck logic asks `FormatRules.allows_fat_deck`, never
  the format.
- **Resolution:** every action is checked before it is applied, nothing is undone later; deterministic. Order and
  flags: `docs/spec.md`. Never delete a matchup automatically.
- **Change handling:** syncs are staged and reviewed by outcome; matchups keep the last approved state until the review
  is done. Card-DB updates apply to every deck at once, with no review (#80).
- Hero text that changes deckbuilding or slots lives in small tables in `domain/` with a slow test checking the
  phrase in the card data.

## Gotchas

- **Fabrary:** import only text and/or the decklist registration pdf, never its API (`docs/fabrary.md`); HTTP (httpx)
  only in `scripts/`. The importer lives in `importers/fabrary/` and fails naming the line or page. The main/sideboard
  split is inferred from the PDF matchups; the user edits it on the deck.
- **Privacy:** registration pdfs hold personal data on page 1: never store or commit it. Fixtures
  (`tests/fixtures/fabrary/`, `-text`) are redacted with the placeholder id `01ARZ3NDEKTSV4RRFFQ69G5FAV`; never commit
  captures or real deck links or ids.
- **Deck identity** is the tool's own id. `Deck.fabrary_link` is optional, may be shared by several decks and is never
  asked for; `Deck.fabrary_name` is separate from `name`, which a sync never changes. A card missing from the card
  data fails the import. Target pick and sync: `changes/sync_target.py`.
- **Card data** comes only from the vault CSV via `scripts/fetch_cards.py`; never edit it by hand. Legality
  corrections go in the gitignored `data/legality_overrides.toml` (`docs/card_data.md`). New bold terms, type words
  and rarities get optimistic defaults and are listed by the fetch (`docs/card_data.md`). Real-data slow tests check
  invariants, never exact counts, and use the session fixtures in `tests/conftest.py`
  (`tests/factories.no_card_data()` when the download is missing). CI can't fetch the card data (403), so those tests
  run only locally. Pinned files are `-text` in `.gitattributes`.
- **PDF:** print with `pdf.render.fit_pdf` (two passes per size): only `long_matchups` may split across columns.
- **Workflow skills, agents, hooks and scripts** live in the `py-flow` plugin (public `twzoom/claude-mods`: issues and
  changes go there). Its `guard_worktree_cd` hook blocks `cd` into a worktree in the main session. Its
  `ruff_after_edit` hook neither fixes nor reports F401, F821 and F841 (the next edit usually resolves them; a
  `# noqa: F401` would show as RUF100); `py-check` and prek still fail on them.
