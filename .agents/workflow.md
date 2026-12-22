# Project rules of the issue workflow

The skills and the reviewer agent are project-independent; they read this file first and refer to its sections by
name. Settings that scripts read are in `workflow.toml`.

## Spec

`docs/spec.md` is the product spec (read it by section). `docs/README.md` covers APIs, setup and structure.

## Plan review

Only for a migration or anything that deletes data. Plans themselves come from the planner subagent when an issue
changes stored data or a public API, or is a migration or deletes data. The session plans the others itself, in a
plan file when they need more than one commit.

## Code review

Needed, except for a change that meets all of these: at most 100 changed lines outside tests and prose docs; a
behavior change has a test; no change to public APIs, stored data, security or privacy, dependencies, CI, or the
instructions agents follow; and `py-check` passes. One pass, then one check of the fixes when a BLOCKING finding
changed more than tests and prose docs.

## Privacy

- Issues and PRs are public: no real Fabrary deck links or ids, no personal data from PDF exports.
- Tests, screenshots and checks use only the redacted fixtures (`tests/fixtures/fabrary/`), never the owner's
  exports or database.

## Issues

- A bug's "Context" names the format, the deck (redacted) and the commit or version.

## Worktree

`pr-flow start` copies the card data into the worktree, installs the web packages and runs `uv sync --all-extras`
(`[worktree]` of `workflow.toml`).

## Agent check

Due paths (`[visible] paths` of `workflow.toml`): `web/src/`, the package's `services/` (view texts) and `pdf/`,
`domain/icons.py` and `domain/icon_art/`. The app is the web app. A change to what is printed is a visible
change.

- App: the step file (format: `docs/ui_check.md`) fills the app's test database with `import_fixture`, then the
  matchups, rules or tags the screen needs. `pr-flow check` starts the app on a fresh test database. The review app
  (`pr-flow review <n>`, the review link of a `merge:manual` PR) is the owner's: it shows a copy of the owner's
  database unless the branch changes database code (`DATABASE_CODE_PATHS` of `services/review_db.py`). Agents never use
  it and never read what it shows.
- PDF: `uv --directory <worktree> run --extra pdf python scripts/render_sample_pdfs.py --out <scratchpad dir>`, then
  Read the PDFs. The sample has default settings only: for a change that shows only with other settings (page size,
  columns, field toggles, needs-attention), start the web app by hand on a test database
  (`uv --directory <worktree> run --extra api python scripts/web.py run --test-db`, never `pr-flow review`), fill it
  like the App check, set them on its Print screen (they save at once), save the deck's PDF from
  `GET /api/decks/<id>/pdf` and read it; stop the app afterwards. For `checked`, the sha is the worktree HEAD the PDF
  was rendered at.
- Browser not installed: relabel the issue (`pr-flow relabel <n>`) and report
  `uv run python scripts/ui_screenshots.py install`; don't download it yourself.

## Stacked PR

Here the worktree steps mean: the `setup` command copies the card data (`data/cards/VERSION` and the folder it names)
into the worktree's `data/cards/`, then `uv --directory .agents/worktrees/<n> sync --all-extras`.

## Reviewer

The reviewer runs on the model of its tier (`[models]` in `workflow.toml`). Only a model named here or in the
host's own instructions overrides it.

## Review checks

- Correctness: pitch 0 is falsy, the counting rules, deterministic resolution (`AGENTS.md`, domain essentials).
- The comments and docstrings of the changed code and its test folder still hold.
