"""Check that a wheel holds what the installed app needs: ``check_wheel.py FILE.whl``.

The installed app has no checkout: the built web app, the OCR model, the
migrations, the PDF template and the icons must all be inside the wheel, and
the ``fab-sideboard`` command must be declared. Exit status 1 names what is
missing. Used by the release and the pull request jobs and by the wheel test.
"""

import sys
import zipfile
from pathlib import Path

PACKAGE = "fab_sideboard_companion/"
REQUIRED = (
    "api/webapp/index.html",
    "importers/fabrary/ocr/eng.traineddata",
    "importers/fabrary/ocr/model.sha256",
    "importers/fabrary/ocr/LICENSE",
    "importers/fabrary/ocr/NOTICE",
    "store/migrations/env.py",
    "store/migrations/versions/0001_initial.py",
    "pdf/templates/sheet.html.j2",
    "py.typed",
)
"""Files below the package folder that the installed app reads."""
ENTRY = "fab-sideboard = fab_sideboard_companion.cli:entry"


def missing(wheel: Path) -> list[str]:
    """Return what the wheel lacks, as readable lines (empty: it is complete)."""
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        entry_points = [
            archive.read(name).decode("utf-8")
            for name in names
            if name.endswith(".dist-info/entry_points.txt")
        ]
    lacking = [name for name in REQUIRED if PACKAGE + name not in names]
    if not any(ENTRY in text for text in entry_points):
        lacking.append(f"entry point {ENTRY}")
    if not any(name.startswith(PACKAGE + "api/webapp/assets/") for name in names):
        lacking.append("api/webapp/assets/ (the built web app's files)")
    return lacking


def main(argv: list[str] | None = None) -> int:
    """Check the wheel named on the command line; return a process exit code."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write("usage: check_wheel.py FILE.whl\n")
        return 2
    lacking = missing(Path(args[0]))
    for line in lacking:
        sys.stderr.write(f"check_wheel: missing {line}\n")
    return 1 if lacking else 0


if __name__ == "__main__":
    sys.exit(main())
