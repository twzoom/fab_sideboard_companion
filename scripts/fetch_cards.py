"""Download the card data: ``uv run python scripts/fetch_cards.py``.

The work is in ``fab_sideboard_companion.fetch.cards_fetch`` (its docstring
says what a run does); this is its command line, for a checkout.
"""

import sys

from fab_sideboard_companion.fetch.cards_fetch import main

if __name__ == "__main__":
    sys.exit(main())
