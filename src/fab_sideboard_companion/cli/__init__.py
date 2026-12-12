"""The ``fab-sideboard`` command: start the app, or one of its maintenance tasks.

``fab-sideboard`` starts the app on this machine and opens it in the browser;
``fetch-cards`` downloads the card data (the first start does it too, with
progress), ``setup-pdf`` installs the PDF libraries on Windows and ``version``
prints the version. The test and review databases are for developers and stay
in ``fab_sideboard_companion.api`` (``-m``).
"""

import argparse
import socket
import sys
import threading
import time
import webbrowser
from importlib import metadata
from typing import TYPE_CHECKING

import uvicorn

from fab_sideboard_companion import services
from fab_sideboard_companion.api.__main__ import HOST, PORT
from fab_sideboard_companion.api.app import create_app
from fab_sideboard_companion.fetch import cards_fetch, pango
from fab_sideboard_companion.services.options import AppOptions

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

PACKAGE = "fab-sideboard-companion"
READY_TIMEOUT = 60.0
"""Seconds to wait for the server before giving up opening the browser."""
_POLL = 0.1
_COMMANDS = ("fetch-cards", "setup-pdf", "version")


def version() -> str:
    """Return the installed version of the package."""
    try:
        return metadata.version(PACKAGE)
    except metadata.PackageNotFoundError:
        return "unknown"


def port_is_free(port: int) -> bool:
    """Return whether nothing listens on ``HOST:port`` and it can be bound."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if sys.platform != "win32":
            # Like uvicorn: a restart right after Ctrl+C meets TIME_WAIT sockets.
            # Not on Windows, where the option would allow a second bind.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((HOST, port))
        except OSError:
            return False
    return True


def _answers(port: int) -> bool:
    try:
        with socket.create_connection((HOST, port), timeout=1):
            return True
    except OSError:
        return False


def open_when_ready(
    port: int,
    opener: Callable[[str], object] = webbrowser.open,
    timeout: float = READY_TIMEOUT,
) -> bool:
    """Open the app in the browser once the server answers; return whether it did."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _answers(port):
            opener(f"http://{HOST}:{port}")
            return True
        time.sleep(_POLL)
    return False


def serve(port: int, *, open_browser: bool) -> int:
    """Start the app on ``port`` (blocks until it stops); return an exit code."""
    if not port_is_free(port):
        sys.stderr.write(
            f"fab-sideboard: port {port} is already in use (is the app already "
            f"running? try http://{HOST}:{port}, or start it with --port N)\n"
        )
        return 1
    services.use_options(AppOptions())
    if open_browser:
        threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    sys.stdout.write(
        f"FaB Sideboard Companion: http://{HOST}:{port} (Ctrl+C stops it)\n"
    )
    sys.stdout.flush()
    uvicorn.run(create_app(), host=HOST, port=port)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fab-sideboard",
        description=(
            "Start FaB Sideboard Companion on this machine. Other commands: "
            "fetch-cards (download the card data), setup-pdf (install the PDF "
            "libraries, Windows) and version."
        ),
    )
    parser.add_argument("--port", type=int, default=PORT, help="default: %(default)s")
    parser.add_argument(
        "--no-browser", action="store_true", help="don't open the browser"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; return a process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in _COMMANDS:
        command, rest = args[0], args[1:]
        if command == "version":
            sys.stdout.write(f"{version()}\n")
            return 0
        run = cards_fetch.main if command == "fetch-cards" else pango.main
        return run(rest)
    parsed = _parser().parse_args(args)
    return serve(parsed.port, open_browser=not parsed.no_browser)


def entry() -> None:
    """Console script entry point."""
    sys.exit(main())
