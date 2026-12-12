"""Install the Pango libraries WeasyPrint needs on Windows: ``just setup-pango``.

The work is in ``fab_sideboard_companion.fetch.pango`` (its docstring says what
it does); this is its command line, for a checkout.
"""

import sys

from fab_sideboard_companion.fetch.pango import main

if __name__ == "__main__":
    sys.exit(main())
