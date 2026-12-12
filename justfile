# Dev commands. `just` alone lists them; install it first (docs/README.md, "Setup").
# Options pass through: `just fetch-cards --full-products`, `just render-pdfs --out out`.
# An argument with spaces needs its own inner quotes: `just test -k '"a or b"'`.
# The Streamlit recipes never put `src` on PYTHONPATH (see ui/__init__.py).

# PowerShell on Windows, so no Unix shell is needed there.
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# List the recipes.
[private]
default:
    @just --list

# First-time setup: install dependencies and fetch the card data.
setup: sync fetch-cards

# Install the dependencies, extras included.
sync:
    uv sync --all-extras

# Run the Streamlit app on your deck library.
run:
    uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py

# Run the Streamlit app on a throwaway test database.
run-test-db:
    uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py -- --test-db

# Run the new web app on your deck library (--test-db, --review-db, --port N); needs Node.
run-web *args:
    uv run --extra api python scripts/web.py run {{ args }}

# Develop the web app: API and Vite, reloading on every edit (--test-db).
dev-web *args:
    uv run --extra api python scripts/web.py dev {{ args }}

# Build the web app into web/dist.
build-web:
    uv run python scripts/web.py build

# Check the web app: Biome, types, Vitest and the API client.
test-web:
    uv run python scripts/web.py check

# Fix and format the web app's code.
format-web:
    uv run python scripts/web.py format

# Regenerate the web app's API client, after a change to the API.
web-client:
    uv run --extra api python scripts/web.py client

# Run the API alone on this machine (--test-db, --review-db, --port N).
run-api *args:
    uv run --extra api python -m fab_sideboard_companion.api {{ args }}

# Run the fast tests; pass pytest options (a path, -k, -x).
test *args:
    uv run pytest {{ args }}

# Run the full suite with card data in parallel, as before a push.
[env("FAB_REQUIRE_CARD_DATA", "1")]
test-full *args:
    uv run pytest -m "slow or not slow" -n auto {{ args }}

# Run the browser test on the built web app (just build-web first; just install-browser once).
[env("FAB_BROWSER_TEST", "1")]
test-browser *args:
    uv run pytest tests/browser {{ args }}

# Card data: download the vault and legality lists (--full-products, --no-apply, --db PATH).
fetch-cards *args:
    uv run python scripts/fetch_cards.py {{ args }}

# OCR model: restore the model (data/ocr/eng.traineddata).
fetch-ocr-model *args:
    uv run python scripts/fetch_ocr_model.py {{ args }}

# Tools and dependencies: update uv, Pythons and the lockfile (--bump-requires-python, --skip-self).
update-deps *args:
    uv run python scripts/update.py {{ args }}

# Render the sample PDFs (--out PATH).
render-pdfs *args:
    uv run --extra pdf python scripts/render_sample_pdfs.py {{ args }}

# Windows: install the Pango libraries for PDF rendering (--dir PATH, --force).
setup-pango *args:
    uv run python scripts/setup_pango.py {{ args }}

# Install the screenshot browser for the agent UI check (--force).
install-browser *args:
    uv run python scripts/ui_screenshots.py install {{ args }}
