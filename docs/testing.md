# Testing

## Full suite

```sh
FAB_REQUIRE_CARD_DATA=1 uv run pytest -m "slow or not slow" -n auto
```

It runs in parallel with pytest-xdist, and `.claude/scripts/pr_flow.py test` runs it the same way. The pre-commit
fast tests (`prek.toml`) and CI (`.github/workflows/ci.yml`, a 2-core runner) stay serial.

It fits the Bash tool's 10-minute limit, as `pr_flow.py test` runs it: 2 to 2.5 minutes on the machine below.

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
