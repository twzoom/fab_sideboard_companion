"""The UI's session state: which screen is shown and the import flow's data.

Only plain data lives here (deck ids, parsed exports, the choice, the stage,
split edits, loadout picks), never ``Deck`` rows. Widget keys are listed too,
so callbacks can set them before the widgets are drawn.
"""

from enum import StrEnum
from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.changes.sync import DeckChoice, StagedSync, SyncTarget
from fab_sideboard_companion.domain.enums import PdfSplitMode, PitchDisplay
from fab_sideboard_companion.importers import ParsedExports
from fab_sideboard_companion.ui.models import WornState

if TYPE_CHECKING:
    from fab_sideboard_companion.ui.models import Counts


class Page(StrEnum):
    """Which screen the main area shows."""

    HOME = "home"
    """The open deck, or the empty states when none is open."""
    IMPORT = "import"
    CHOICE = "choice"
    REVIEW = "review"


class Flash(StrEnum):
    """How a one-render message is shown."""

    SUCCESS = "success"
    INFO = "info"
    TOAST = "toast"


PAGE = "page"
OPEN_DECK = "open_deck"
DECK_RADIO = "deck_radio"
"""The sidebar radio's widget key: synced from ``OPEN_DECK`` before it is drawn."""
IMPORT_TEXT = "import_text"
IMPORT_UPLOAD = "import_upload"
"""Prefix of the uploader's key; ``UPLOAD_VERSION`` is appended (to clear it)."""
UPLOAD_VERSION = "upload_version"
IMPORT_ERROR = "import_error"
PARSED = "parsed"
CHOICE = "choice"
CHOICE_ERROR = "choice_error"
STAGED = "staged"
STAGE_ERROR = "stage_error"
REVIEW_ERROR = "review_error"
REVIEW_STALE = "review_stale"
SIDE_EDITS = "side_edits"
"""The sideboard copies of deck cards the user set, per card key."""
WORN = "worn"
"""The review's worn state (``models.WornState``); missing: derived from the split."""
FLASHES = "flashes"
DELETE_OPENED_AT = "delete_opened_at"
RENAMING = "renaming"
"""The id of the deck whose rename box is open, ``None`` for none."""
PITCH_DISPLAY = "pitch_display"
"""The app-wide pitch display setting, read from the database once per run."""
CHOSEN_TARGET = "chosen_target"
SPLIT_CHOICE = "split_choice"
"""The PDF split mode picked in the review (a ``PdfSplitMode``); saved only on confirm."""

_FLOW_KEYS = (
    IMPORT_ERROR,
    PARSED,
    CHOICE,
    CHOICE_ERROR,
    STAGED,
    STAGE_ERROR,
    REVIEW_ERROR,
    REVIEW_STALE,
    SIDE_EDITS,
    WORN,
    CHOSEN_TARGET,
    SPLIT_CHOICE,
)


def get(key: str, default: object = None) -> object:
    """Return a session value (``default`` when unset)."""
    return st.session_state.get(key, default)


def _typed[T](key: str, kind: type[T]) -> T | None:
    value = st.session_state.get(key)
    return value if isinstance(value, kind) else None


def put(key: str, value: object) -> None:
    """Set a session value."""
    st.session_state[key] = value


def page() -> Page:
    """Return the current screen."""
    return Page(str(get(PAGE, Page.HOME)))


def go(target: Page) -> None:
    """Switch the main area to ``target`` (on the next draw)."""
    put(PAGE, target)


def open_deck_id() -> int | None:
    """Return the open deck's id, or ``None``."""
    return _typed(OPEN_DECK, int)


def open_deck(deck_id: int | None) -> None:
    """Open ``deck_id`` (``None``: no deck open) and show it."""
    put(OPEN_DECK, deck_id)
    put(RENAMING, None)
    go(Page.HOME)


def drop_flow() -> None:
    """Forget the import flow: parsed exports, choice, stage, edits, picks."""
    for key in _FLOW_KEYS:
        st.session_state.pop(key, None)


def flash(kind: Flash, message: str) -> None:
    """Show ``message`` once on the next draw."""
    put(FLASHES, [*take_flashes(), (kind, message)])


def take_flashes() -> list[tuple[Flash, str]]:
    """Return and clear the pending one-render messages."""
    found = st.session_state.pop(FLASHES, [])
    return [item for item in found if isinstance(item, tuple)]


def parsed() -> ParsedExports | None:
    """Return the parsed exports of the import in progress."""
    return _typed(PARSED, ParsedExports)


def choice() -> DeckChoice | None:
    """Return the target choice the user is asked."""
    return _typed(CHOICE, DeckChoice)


def staged() -> StagedSync | None:
    """Return the staged sync under review."""
    return _typed(STAGED, StagedSync)


def side_edits() -> Counts:
    """Return the split editor's sideboard copies per deck card (edited ones)."""
    edits = _typed(SIDE_EDITS, dict)
    if edits is None:
        edits = {}
        put(SIDE_EDITS, edits)
    return edits


def worn() -> WornState | None:
    """Return the review's edited worn state (``None``: not edited yet)."""
    return _typed(WORN, WornState)


def drop_worn() -> None:
    """Forget the worn state: the loadout section starts from the split again."""
    st.session_state.pop(WORN, None)


def dots_on() -> bool:
    """Return whether pitch shows as colored dots (the setting of this run)."""
    return get(PITCH_DISPLAY) is PitchDisplay.DOTS


def keep_target(target: SyncTarget) -> None:
    """Remember the target of the last stage (for "Stage again")."""
    put(CHOSEN_TARGET, target)


def chosen_target() -> SyncTarget | None:
    """Return the target of the last stage."""
    return _typed(CHOSEN_TARGET, SyncTarget)


def split_choice() -> PdfSplitMode | None:
    """Return the review's chosen PDF split mode, or ``None`` (the deck's own)."""
    return _typed(SPLIT_CHOICE, PdfSplitMode)


def text(key: str) -> str | None:
    """Return a string session value, or ``None``."""
    return _typed(key, str)
