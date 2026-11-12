# fab_sideboard_companion

Companion tool for Flesh and Blood decks built on Fabrary: stores sideboard plans as rules, re-resolves
them when the decklist changes, and prints matchup notes as a PDF. See `spec.md` and `plan.md`.

## Setup

```sh
uv sync --all-extras
uv run python scripts/fetch_cards.py   # download the pinned card database (~23 MB, gitignored)
```

The card database version is pinned in `scripts/fetch_cards.py` and recorded in `data/cards/VERSION`;
`docs/card_data.md` describes the data and the fields the tool uses. Tests do not need the download.
