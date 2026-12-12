# Install FaB Sideboard Companion

For testers: no repository, no Node, no developer tools. For development see `docs/README.md`.

**Systems:** Windows 11 (64-bit, x64) and macOS 15 or newer. Windows on ARM and older macOS versions can't install
the text recognition library (`tesserocr`) without building it.

## 1. Install uv (once)

uv installs the app and the Python it needs (3.15) by itself.

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

```sh
# macOS (Terminal)
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then open a **new** terminal, so that `uv` is found.

## 2. Install the app (one command)

Take the wheel's address from the newest release on the project's GitHub "Releases" page (the file ending in
`.whl`), then run it with `<wheel url>` replaced:

```sh
uv tool install "fab-sideboard-companion[api] @ <wheel url>"
uv tool update-shell   # once; then open a new terminal so that fab-sideboard is found
```

## 3. Start it

```sh
fab-sideboard
```

This starts the app on your computer only (`http://127.0.0.1:8000`) and opens your browser. Ctrl+C stops it.
`fab-sideboard --port 8100` uses another port, `--no-browser` doesn't open the browser.

**First start:** the app downloads the card data of Flesh and Blood (about 35 MB, a few minutes, needs internet) and
shows its progress. Nothing else is needed. If the download fails, the page says why and offers "Try again".

## 4. PDFs

Printing a PDF needs the Pango libraries.

- **Windows:** the Print page offers "Install PDF support" (about 50 MB, a few minutes; or run
  `fab-sideboard setup-pdf`). It is installed for your user only.
- **macOS:** `brew install pango`, then reload the page (and restart the app if it still says it can't load them).
  The app tries Homebrew's folders `/opt/homebrew/lib` and `/usr/local/lib` itself; this is not verified on a Mac yet.
  If PDFs still fail, start the app with `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib fab-sideboard`.

## Your data

Your decks are in one file: `%LOCALAPPDATA%\fab-sideboard-companion\library.db` on Windows,
`~/Library/Application Support/fab-sideboard-companion/library.db` on macOS. Back it up by copying it. The card data
(`cards`) and, on Windows, the PDF libraries (`.tools`) are in the same folder. `FAB_SIDEBOARD_HOME` names another
root for them: `data` and `.tools` below it (the decks stay where they are; `FAB_SIDEBOARD_DB` names another file).

## Update, uninstall

```sh
uv tool install --reinstall "fab-sideboard-companion[api] @ <new wheel url>"   # the newest release
uv tool uninstall fab-sideboard-companion
```

`fab-sideboard version` prints the installed version; `fab-sideboard fetch-cards` downloads newer card data (the app's
"Update card data" button does the same).
