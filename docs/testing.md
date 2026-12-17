# Testing

## Full suite

```sh
FAB_REQUIRE_CARD_DATA=1 uv run pytest -m "slow or not slow" -n auto
```

Run `py-check -C <worktree> --full` from the main checkout to run this suite with card data.
Tests that depend on downloaded fixtures receive the `local_only` marker for `pr-flow ship`.
CI runs the remaining tests in two parallel shards with card data required so an unmarked dependency fails;
its `coverage` job combines them and enforces the threshold.
The commit hook runs no tests.

The web app's checks (`[[check.commands]]` of `workflow.toml`; `just test-web`): Biome, the type check, Vitest, and
that `web/src/client` is what `web/openapi.json` generates. They run in `py-check` when `web/` changed, in the full
suite and in CI. `tests/api/test_web_client.py` compares `web/openapi.json` with the API.

## Browser tests

`tests/browser/` drives the built web app with Playwright on a mini card set (the cards of `sage.pdf` only, so it needs
no card data): import the pdf, edit a matchup, download the PDF; and check that no control moves after an edit. The
tests run only with `FAB_BROWSER_TEST=1`
(`just test-browser`, after `just build-web` and `just install-browser`), so the full suite and `py-check` skip it. CI's
`browser` job runs it, with `FAB_REQUIRE_BROWSER=1` so a missing build or browser fails instead of skipping.

## Layers

Each stage runs tests once; ruff has one job per layer:

- **Edit hook:** fixes and formats the edited file, reports the errors. No tests.
- **`py-check`:** F401, F821 and F841 only (the rules the edit hook skips), plus the changed files' tests.
- **Commit (prek):** ruff on the staged files and typos: the gate for every commit. No tests.
- **Before the push:** `py-check --full` (all of ruff, the full suite, the web checks), once per issue.
- **CI:** once per PR, the clean-room gate; not on `main`, where `pr-flow sweep` reports the PR runs instead.

## Check command

`py-check`, a command of the `py-flow` plugin (on the `PATH` of Claude Code's shell tools, with `pr-flow`), runs every
check on a worktree or the main checkout in one call: on the changed files, or with `--full` on the whole project.

| Option       | Effect                                                                                        |
|--------------|-----------------------------------------------------------------------------------------------|
| `-C DIR`     | Check the checkout of `DIR`, such as a worktree (default: the current folder).                |
| `--base REF` | Changed files are those since the merge base with `REF` (default `origin/main`).              |
| `--no-fix`   | With `--full`: `ruff check` and `ruff format --check`, so no file is changed (for reviewers). |
| `--full`     | Ruff and typos on everything, pyrefly, the full suite in parallel with card data required.    |

Changed files are the committed, staged, unstaged and untracked ones. The steps are ruff (only F401, F821 and F841,
nothing fixed; `--full` runs all of ruff on the project, with fixes and format), pyrefly, unref, typos and pytest on the
selected test files, slow tests included (in parallel above 5 files). All steps run even after one fails. Each prints
one summary line, plus the tool's output when it failed; the exit code is 1 if a step failed (2 if git or the settings
failed).

Selected tests:

- `src/<[project].name>/<pkg>/<a>/<mod>.py`: `tests/<pkg>/test_<a>_<mod>*.py` (an `__init__.py` is named after its
  package)
- `scripts/<x>.py`: `tests/scripts/test_<x>*.py`
- changed test files, and test files importing a changed module or test helper
- a changed `conftest.py`: the test files in its folder and below
- the `[check] tests` of `workflow.toml` for the changed paths

The tests line names the changed source files (Python, templates, migrations) that selected no test (`no tests for:
...`): pick tests for those by hand. This is not a failure.

The slowest tests are the PDF rendering ones (`tests/pdf/`).
