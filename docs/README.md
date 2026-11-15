# fab_sideboard_companion

Companion tool for Flesh and Blood decks built on Fabrary: stores sideboard plans as rules, re-resolves
them when the decklist changes, and prints matchup notes as a PDF. See `docs/spec.md` and `docs/plan.md`.

## Setup

```sh
uv sync --all-extras
uv run python scripts/fetch_cards.py   # download the pinned card database (~23 MB, gitignored)
```

The card database version is pinned in `scripts/fetch_cards.py` (its SHA-256 in `data/cards/card.sha256`,
checked on every load) and recorded in `data/cards/VERSION`;
`docs/card_data.md` describes the data and the fields the tool uses. Tests do not need the download.

Legality and bans come from a snapshot of the official card vault, committed in `data/cards/legality/`
and pinned by `data/cards/legality.sha256`, so setup needs no extra step. To refresh it (owner only, about
80 requests to the vault): `uv run python scripts/fetch_legality.py`.

Card names a Fabrary PDF prints as images (letters its font lacks, such as "ō") are read with Tesseract
OCR: `tesserocr` is a core dependency (its wheels bundle Tesseract; about 57 MB installed on Windows),
and the model `data/ocr/eng.traineddata` (tessdata_fast 4.1.0, Apache-2.0, 4 MB) is committed and
pinned by `data/ocr/model.sha256`, checked before every use. To restore it:
`uv run python scripts/fetch_ocr_model.py`.

## Database

Decks live in one SQLite file, `library.db`, in the OS user data folder (on Windows
`%LOCALAPPDATA%\fab-sideboard-companion\library.db`). Set `FAB_SIDEBOARD_DB` to another file to override it
(`get_engine(path)` overrides both). `store.db.upgrade_database()` creates a new file at the newest schema; an
older file is copied to `library.db.<UTC timestamp>.bak` next to it, then upgraded. `uv run alembic current`
and `uv run alembic upgrade head` use the same location (point the env var at a temp file when experimenting).
Code reads and writes decks and their versions through `store.repo` (functions take a session; the caller commits).
Imports and syncs go through `changes.sync`: `pick_target` (the deck holding the export's link, else the user
picks "new deck" or a deck with the same hero), then `stage_sync` (a review, nothing saved), then `confirm_sync`
(writes in the caller's transaction). `store.repo.delete_deck` deletes a deck with everything stored for it; deck
ids are never reused (a migration that recreates the deck table must keep its sequence).

If an upgrade fails, the backup is restored and the app reports an error naming the backup file; a database written
by a newer app version is refused untouched, and so is a file that holds the app's tables but was not created by its
migrations (no schema version; no backup is made). After a successful upgrade only the 5 newest backups are kept,
the new one always among them (older `.bak` files of that database are deleted where possible; a file that is in use
is skipped and logged; nothing is deleted after a failure).

App-wide settings (for now the pitch display: text or coloured dots) live in the same file (`appsetting` table,
`store.repo.get_pitch_display` / `set_pitch_display`).

## Running the app

```sh
uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py
uv run --extra ui streamlit run src/fab_sideboard_companion/ui/app.py -- --test-db   # try it on a throwaway database
```

With `-- --test-db` (Streamlit passes what follows `--` to the app) the app runs on a new, empty database in a
temp folder, made once per app start and shared by every tab; a banner on every page says so. It wins over
`FAB_SIDEBOARD_DB`, never reads or changes your deck library, and its temp folder is deleted when the app stops.
A killed run leaves its `fab-sideboard-test-db-*` folder behind; the next `--test-db` start removes such folders
when they hold only the test database's own files and no running app is using them. Any other argument stops
the app with a message.

It needs the pinned card data (`scripts/fetch_cards.py`, see Setup) and opens the database above (set
`FAB_SIDEBOARD_DB` to try it on a scratch file). On start it upgrades the database once (a toast names the backup
when one was made); an upgrade error, a database from a newer app or missing card data stops it with a message.
"Import or sync a deck" in the sidebar is the one way in: paste Fabrary's text export, drop its PDF export (or the
text export as a `.txt` file, 2 MB at most), or both. The deck page shows the decklist, deck checks, the default
loadout, the PDF split mode and "Delete deck". Code layout and gotchas: `src/fab_sideboard_companion/ui/CLAUDE.md`.
