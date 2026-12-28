# AGENTS.md

FaB Sideboard Companion: a companion tool for Flesh and Blood decks built on Fabrary. It stores sideboard plans as
**rules** (intent), re-resolves them against the current decklist, and prints matchup notes as a PDF.
`docs/spec.md` is the product spec; `docs/README.md` covers APIs, setup and structure.

## Workflow

One GitHub issue, worktree, PR and session per issue (`/clear` in between): `/py-flow:issue-work`, then
`/py-flow:pr-creation` (new issues: `/py-flow:issue-creation`). Run `pr-flow paths <n>` from the main checkout to find
the rules, settings, plan and worktree (plans, reviews and mockups are local only). Issues are labeled `merge:auto` or
`merge:manual` (the owner merges). Use py-flow 0.31.0. The skills, agents, hooks, `pr-flow` and `py-check` come from
`twzoom/dev-mods`. File plugin issues and changes there.

## Rules

- **Python changes:** while coding run `py-check`; once per issue, before the push, the full suite with card data
  (`docs/testing.md`). **Web changes** (`web/`): `py-check` runs their checks too; after an API change run
  `just web-client`. Never `--no-verify`; no `# noqa` or `# pyrefly: ignore` unless the owner prescribes it. New
  behavior gets tests, bug fixes regression tests. Keep docs, `AGENTS.md` and `CLAUDE.md` under 75 lines
  (except `docs/README.md`, `docs/spec.md`, `docs/card_data.md` and `docs/fabrary.md`).
- **uv only:** run Python tools through uv. Write a commit message to a file and use `git commit -F <file>`.
- **Python:** never run bare `python`, `python3` or `pip`, heredocs and pipes included: a hook blocks the whole
  command. Use `uv run --no-project --python ">=3.14" python -` for scripts, or `uv run python` when the project's
  packages are needed.
- **Unused code:** the edit hook runs ruff but neither fixes nor reports F401, F821 and F841; `py-check` and prek
  still fail on them, so run `py-check` before assuming an edit is clean.
- **Layers:** library (domain, cards, formats, engine, importers) -> store, changes, pdf, fetch (the downloads) ->
  `services` (the services and their view models, plain text) -> the `api` (FastAPI, routes and schemas only, and the
  built app); never the other way round (`test_layering.py`). `web/` (React, Mantine) is the UI and reaches the app
  only through its generated API client. The API calls the library's actions and reads its data only through
  `services`; library types, constants and errors may be imported directly. The PDF renderer only reads resolved
  matchups.
- **Storage:** the models are the schema, there are no migrations (opening a library only adds the missing tables of
  `store.db.ADDED_TABLES`), and existing library files must keep working (see
  `docs/README.md` "Database" before changing a model). Store intent, compute results: rules are the truth, resolved
  configurations are never persisted, nothing stored points at a deck version.
- **Spelling:** American; quotes of card data and Fabrary text keep theirs (add the word to `_typos.toml`).
- **Tests:** test modules never import each other (shared code: `*_helpers.py`). An autouse fixture keeps the user's
  database untouched. Crouching Tiger is Ephemeral: use Goldfin Harpoon as the pitchless deck card. CI has no card
  data, so real-data tests run only locally; they check invariants, never exact counts.
- **Traps** go in comments or docstrings next to the code they are about (test traps: the folder's `__init__.py`,
  conftest or helpers), never in a subsystem `AGENTS.md`. Read those before changing a subsystem or its tests.
  Docstrings are brief Google style. No dates or issue numbers in code or docs; an odd rule says "owner decision".

## Domain essentials (details in docs/spec.md)

- **Card identity is name + pitch.** Pitchless cards use `Pitch.WHITE` (0), never `None`; it is falsy, so never write
  `if pitch:`. Copy limits, tags, rules and counts all use this key.
- **Counting:** hero, tokens, `Card.is_non_deck` and back faces never count. Deck equipment
  (`Card.is_deck_equipment`) is a deck card, never loadout. Fat-deck logic asks `FormatRules.allows_fat_deck`, never
  the format.
- **Resolution:** every action is checked before it is applied, nothing is undone later; deterministic. Never delete a
  matchup automatically.
- **Change handling:** syncs are staged and reviewed by outcome; matchups keep the last approved state until the review
  is done. Card data updates apply to every deck at once, with no review.
- Hero text that changes deckbuilding or slots lives in small tables in `domain/` with a slow test checking the phrase
  in the card data.

## Boundaries

- **Fabrary:** import only the card list txt and/or the decklist registration pdf, never its API (`docs/fabrary.md`);
  HTTP (httpx) only in `fetch/` and `scripts/` (owner decision: the installed app downloads the card data itself).
- **Privacy:** registration pdfs hold personal data on page 1: never store or commit it. Fixtures
  (`tests/fixtures/fabrary/`) are redacted with the placeholder id `01ARZ3NDEKTSV4RRFFQ69G5FAV`; never commit captures
  or real deck links or ids.
- **Card data** is never edited by hand; corrections and review of new terms: `docs/card_data.md`.
