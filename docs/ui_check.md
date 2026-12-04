# UI check: screenshots of the app

`scripts/ui_screenshots.py` drives a running app with a headless browser and saves screenshots, so an agent can compare
a screen with its mockup (the `pr_creation` skill's agent check and `.claude/workflow.md`). It runs a JSON step file
written for the change at hand; a new screen needs no code change.

## Setup

Install the browser once (details in `docs/README.md`):

```sh
uv run python scripts/ui_screenshots.py install
```

## Running

For an issue worktree, one command from the main checkout starts the app, takes the screenshots and always stops the
app (the worktree must be clean; it prints the commit shown):

```sh
uv run --no-project .claude/scripts/pr_flow.py check N --steps FILE --out DIR
```

After comparing them, `pr_flow.py checked N --note TEXT [--head SHA]` records the check for that commit; a later
commit makes the record stale. `pr_flow.py ship` and `merge` merge a PR that needs the check only with a record for
its head: changes under the `[visible] paths` of `.claude/workflow.toml` (the package's `ui/` and
`pdf/`, `.streamlit/`, `domain/icons.py`, `domain/icon_art/`), and every later head
once `--visible` was passed (a visible change elsewhere). `ship` then stops after opening the PR,
with exit code 3.

By hand: start the app on a test database (`pr_flow review <n>`, or `streamlit run ... -- --test-db`), then:

```sh
uv run python scripts/ui_screenshots.py run --issue N --steps FILE --out DIR
```

- `--issue N` finds the app that `pr_flow review N` started; `--url http://localhost:PORT` (or `127.0.0.1`) names
  another local one. Give exactly one of the two.
- `--steps FILE`: the step file. `--out DIR`: the screenshot folder.
- `--width` (default 1280): the window width in pixels. `--timeout` (default 30): seconds to wait per step.

From a worktree, `uv --directory <worktree> run python scripts/ui_screenshots.py run ...` runs that branch's script
and fixtures (give `--steps` and `--out` as absolute paths).

## Safety rules

- Only a local app: `http://localhost:PORT` or `http://127.0.0.1:PORT`. A step that leaves that origin, also in a
  new tab, fails.
- Only an app showing the test-database banner: otherwise nothing is done.
- Only the redacted fixtures of `tests/fixtures/fabrary/` can be uploaded or imported. Never the owner's exports or
  database.
- `--out` must be outside the repository. Earlier screenshots of the script in it (`NN-name.png`, `error.png`) are
  deleted first; other files stay.

## Step file

`{"steps": [...]}`, run in order after the home page has loaded. Each step's `do` names its kind; unknown fields are
refused. After every step but `screenshot` the script waits until the app has stopped running.

| `do` | Fields | What it does |
| --- | --- | --- |
| `goto` | `path` (default `/`) | Loads the page: a new Streamlit session, so the open screen and unsaved input are gone |
| `click` | a target, `nth` (default 0) | Clicks the `nth` match, counted from 0 |
| `fill` | a target, `value` | Types the value and commits it (Enter; text areas and fields in a form are left instead; dropdowns: below) |
| `upload` | a target, `fixture` | Gives a file uploader a fixture and waits until it shows the file |
| `wait_for` | a target, `timeout` | Waits until the target is visible |
| `screenshot` | `name`, a target (optional) | Saves the whole page as `NN-name.png`, scrolled to the target first |
| `import_fixture` | `text` and/or `pdf`, `format` (optional) | Creates a deck from fixtures (below) |

`fill` on a selectbox or multiselect picks one option, never "Select N matches": the one whose text is the value,
else the only one containing it. A widget that takes new input picks an existing option only when it equals the value
(case aside), else adds the value. The step fails when no option or several could be meant, also for an option already
picked or not offered; one `fill` per multiselect option.

A screenshot's `name` uses `a-z`, `0-9`, `_` and `-`, once per file. `fixture`, `text` and `pdf` are file names
inside `tests/fixtures/fabrary/`.

### import_fixture

Starts on the "Import Deck" page: the home page while no deck is saved (a fresh test database), or after the
sidebar's "Import Deck"; anywhere else it fails with "open the import box first". It gives the `text` and/or `pdf`
fixture to the drop box, clicks "Import", chooses a new deck if asked and waits for the deck page. When the new deck
needs a loadout pick, it wears a candidate in each pending group (never "Leave empty") and clicks "Save". A loadout
item's button key is `eq__<pending group or item>__<Row>__i_<icon>__<card>__<copy>` (`key_prefix`).

When the app asks for the new deck's format (a `pdf` alone whose hero fits several formats, or none), the step picks
the option `format` names (for example `"Living Legend"`); a format dropdown without the field fails the step.

The first later step that reruns the app puts the deck page back on its Deck tab: click the wanted `tab` again after
that step.

## Targets

A step names exactly one target (`screenshot`: at most one). Targets match **visible** elements only (hidden tabs and
collapsed expanders don't count); where several match, `wait_for`, `fill`, `upload` and `screenshot` take the first.

| Target | Matches |
| --- | --- |
| `button` | A button by its name. `st.link_button` is a link: use `text` for it |
| `tab` | A tab by its name |
| `label` | A field by its label; for `upload`, the file uploader showing that text. Checkboxes, toggles and radio options are clicked by their label |
| `text` | Any element by its text |
| `key` | The widget with this Streamlit `key`; the button, input or uploader inside it is used |
| `key_prefix` | The same for keys starting like this |

- `"exact": false` (only `button`, `tab`, `text`) matches a part of the name, ignoring case; the default is the whole
  name.
- Streamlit writes a key into the page with every character outside `a-z`, `A-Z`, `0-9`, `_` and `-` as `-`; give the
  key as the code does. A prefix also matches inside another key: `import_` finds the box `import_box` and the
  button `import_run`.
- `upload` with `key` `import_box` gives the drop box a file; it fails with the box's message if the box refuses it.
- Click a checkbox or toggle by `label`: a `key` click may hit its container and not toggle it.

## Failures

A failed step stops the run, prints one line naming the step and saves `error.png` (not of an app without the
banner). Exit codes: `0` done; `1` a step, the app or the browser failed; `2` nothing was started (bad command line,
step file, fixture, `--out` or app record, or the browser is not installed).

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
