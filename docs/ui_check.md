# UI check: screenshots of the app

`scripts/ui_screenshots.py` drives a running app with a headless browser and saves screenshots, so an agent can compare
a screen with its mockup. It runs a JSON step file written for the change at hand.

## Running

Install the browser once with `uv run python scripts/ui_screenshots.py install`. For an issue worktree, one command
from the main checkout starts the app, takes the screenshots and stops it (the worktree must be clean):

```sh
pr-flow check N --steps FILE --out DIR
pr-flow checked N --note TEXT [--head SHA]   # after comparing; a later commit makes the record stale
```

`ship` and `merge` need that record when a path under `[visible] paths` of `.claude/workflow.toml` changed, or once
`--visible` was passed. By hand: start the app on a test database (`... -- --test-db`; never `pr-flow review`, whose
app may show the owner's data), then
`uv run python scripts/ui_screenshots.py run --issue N --steps FILE --out DIR` (or `--url http://localhost:PORT`).
`uv --directory <worktree> run ...` runs that branch's script and fixtures (give absolute `--steps` and `--out`).

## Safety rules

- Only a local app (`localhost` or `127.0.0.1`) that shows the test-database banner; a step that
  leaves that origin, also in a new tab, fails.
- Only the redacted fixtures of `tests/fixtures/fabrary/` can be uploaded or imported. Never the owner's exports or
  database.
- `--out` must be outside the repository; the script deletes its earlier screenshots there.

## Step file

`{"steps": [...]}`, run in order after the home page has loaded; each step's `do` names its kind: `goto` (a new
Streamlit session: the open screen and unsaved input are gone), `click`, `fill`, `upload`, `wait_for`, `screenshot`
and `import_fixture` (creates a deck from fixtures; `format` names the option when the app asks for one). `fixture`,
`text` and `pdf` are file names inside `tests/fixtures/fabrary/`. A step names one target: `button`, `tab`, `label`,
`text`, `key` or `key_prefix`; only visible elements match.

Streamlit traps:

- `st.link_button` is a link: use `text`. Click a checkbox or toggle by `label`: a `key` click may hit its container.
- Keys appear in the page with every character outside `a-zA-Z0-9_-` as `-`; give the key as the code does. A prefix
  also matches inside another key (`import_` finds `import_box` and `import_run`).
- `fill` on a selectbox that takes new input adds the value unless it equals an option; one `fill` per multiselect
  option.
- `import_fixture` starts only on the "Import Deck" page. After it, the first step that reruns the app puts the deck
  page back on its Deck tab: click the wanted `tab` again.

## Example

From a fresh test database to the "Match deck statistics" of the PDF export page:

```json
{
  "steps": [
    {"do": "import_fixture", "text": "deck1.txt"},
    {"do": "click", "tab": "Matchups"},
    {"do": "click", "text": "Not started", "exact": false},
    {"do": "click", "key_prefix": "mlist_create_"},
    {"do": "click", "button": "Back to deck"},
    {"do": "click", "tab": "Matchups"},
    {"do": "click", "key": "mlist_export"},
    {"do": "wait_for", "text": "Match deck statistics"},
    {"do": "screenshot", "name": "stats", "text": "Match deck statistics"}
  ]
}
```
