# Testing

## Full suite

```sh
FAB_REQUIRE_CARD_DATA=1 uv run pytest -m "slow or not slow" -n auto
```

It runs in parallel with pytest-xdist, and `.claude/scripts/pr_flow.py test` runs it the same way. The pre-commit
fast tests (`prek.toml`) and CI (`.github/workflows/ci.yml`, a 2-core runner) stay serial.

It fits the Bash tool's 10-minute limit, as `pr_flow.py test` runs it: 2 to 2.5 minutes on the machine below.

## Check command

`scripts/check.py` runs every check on a worktree (or the main checkout) in one call, from any folder inside it:

```sh
uv run python scripts/check.py                  # the changed files
uv run python scripts/check.py --full           # the whole project and the full suite
```

| Option       | Effect                                                                                        |
|--------------|-----------------------------------------------------------------------------------------------|
| `--base REF` | Changed files are those since the merge base with `REF` (default `origin/main`).              |
| `--no-fix`   | Only report: `ruff check` and `ruff format --check`, so no file is changed (for reviewers).   |
| `--full`     | Ruff and typos on everything, pyrefly, the full suite in parallel with card data required.    |

Changed files are the committed, staged, unstaged and untracked ones. The steps are ruff (check with fixes, then
format), pyrefly, typos and pytest on the selected test files, slow tests included (in parallel above 5 files). All
steps run even after one fails. Each prints one summary line, plus the tool's output when it failed; the exit code
is 1 if a step failed (2 if git failed).

Selected tests:

- `src/fab_sideboard_companion/<pkg>/<a>/<mod>.py`: `tests/<pkg>/test_<a>_<mod>*.py` (an `__init__.py` is named after
  its package)
- `scripts/<x>.py`: `tests/scripts/test_<x>*.py`; `.claude/**/<x>.py`: `tests/hooks/test_<x>*.py`
- changed test files, and test files importing a changed module or test helper
- a changed `conftest.py`: the test files in its folder and below

The tests line names the changed source files (Python, templates, migrations) that selected no test (`no tests for:
...`): pick tests for those by hand. This is not a failure.

A `--full` run took 134 s on the machine below (2026-11-28, 3281 tests), within the 10-minute limit, so it is not
split.

## pytest-xdist trial (issue #85, 2026-11-28)

Machine: Windows 11, Intel i7-8700K (6 cores, 12 logical CPUs), 32 GB RAM. 3259 tests (3258 passed, 1 skipped:
no symlinks on this system), card data installed, `FAB_REQUIRE_CARD_DATA=1`. Times are wall clock.

| Run                          | Workers | Time          |
|------------------------------|---------|---------------|
| Serial                       | none    | 360 s         |
| `-n auto`, first run         | 12      | 125 s         |
| `-n 6`                       | 6       | 126 s         |
| `-n 4`                       | 4       | 195 s         |
| `-n auto`, 5 runs in a row   | 12      | 123 to 146 s  |

- **Worker count:** `-n auto` (12 here); no fixed count was measurably faster.
- **Consecutive green parallel runs:** 5 with `-n auto`, after 3 earlier green parallel runs.
- **Conflicts found:** none, so no test or fixture changed. Each test has its own `tmp_path` (database, legality
  overrides), session fixtures are built once per worker, the temp folders inside the repo (`project_tmp`) have unique
  names, and no failure came from ports, the browser or PDF rendering.
- **Decision:** adopted. Every parallel run passed and the suite takes about a third of the serial time.

The slowest tests are the PDF rendering ones (`tests/pdf/`); each takes longer when all workers are busy.
