# UI check: screenshots of the app

`scripts/ui_screenshots.py` drives the running web app with a headless browser and saves
screenshots, so an agent can compare a screen with its mockup. It runs a JSON step file written for the
change at hand.

## Running

Install the browser once with `uv run python scripts/ui_screenshots.py install`. For an issue worktree, one command
from the main checkout starts the app, takes the screenshots and stops it (the worktree must be clean):

```sh
pr-flow check N --steps FILE --out DIR
pr-flow checked N --note TEXT [--head SHA]   # after comparing; a later commit makes the record stale
```

`ship` and `merge` need that record when a path under `[visible] paths` of `.claude/workflow.toml` changed, or once
`--visible` was passed. By hand: start the app on a test database (`just run-test-db`; never `pr-flow review`,
whose app may show the owner's data), then `uv run python scripts/ui_screenshots.py run --issue N --steps FILE --out
DIR` (or `--url http://localhost:PORT`). `uv --directory <worktree> run ...` runs that branch's script and fixtures
(give absolute `--steps` and `--out`).

## Safety rules

- Only a local app (`localhost` or `127.0.0.1`) that shows the test-database banner; a step that
  leaves that origin, also in a new tab, fails.
- Only the redacted fixtures of `tests/fixtures/fabrary/` can be imported. Never the owner's exports or
  database.
- `--out` must be outside the repository; the script deletes its earlier screenshots there.

## Step file

`{"steps": [...]}`, run in order after the home page has loaded; each step's `do` names its kind: `goto` (a new
page load; unsaved input is gone), `click`, `fill`, `wait_for`, `screenshot` and `import_fixture` (creates a deck
from fixtures; `format`: `CC`, `SAGE` or `LL`, where the exports state none). `import_fixture` writes to the test
database and opens the deck list; the Decks page's own drop box is not driven. `text` and `pdf` of that step are
file names inside `tests/fixtures/fabrary/`. A step names one target: `button`, `tab`, `label` or `text`; only
visible elements match. The tabs and the Decks and Export buttons are links: use `text`.

## Example

From a fresh test database to a deck's Matchups tab:

```json
{
  "steps": [
    {"do": "import_fixture", "text": "deck1.txt"},
    {"do": "click", "text": "Deck"},
    {"do": "click", "text": "Matchups"},
    {"do": "screenshot", "name": "matchups"}
  ]
}
```
