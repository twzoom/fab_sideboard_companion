"""What the Import Deck page's box holds.

The drop box component sends what was dropped, picked or pasted as untrusted
plain data (``received``). The box keeps one item per kind, told apart by
content (``importers.input_kind``): a new kind of input (e.g. a Fabrary link)
is added there and gets its labels here; the page stays as it is.
"""

import base64
import binascii
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from fab_sideboard_companion.importers import InputKind, input_kind

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


MAX_UPLOAD_BYTES = 2 * 1024 * 1024
"""The limit for one dropped file or pasted text (owner decision: 2 MB)."""

PDF_PASTED = "A PDF was pasted as text; drop the PDF file itself instead."

_EXTENSIONS = (".pdf", ".txt")
_MAX_ENCODED = 4 * ((MAX_UPLOAD_BYTES + 2) // 3)
_ORDER = (InputKind.TEXT, InputKind.PDF)


@dataclass(frozen=True)
class ImportItem:
    """One input in the box. ``name`` is ``None`` for pasted text."""

    kind: InputKind
    name: str | None
    size: int
    data: str | bytes = field(repr=False)
    """Never printed: a registration pdf holds personal data."""


@dataclass(frozen=True)
class BoxUpdate:
    """The box after an input, with the messages of what was refused."""

    items: tuple[ImportItem, ...]
    problems: tuple[str, ...]


class _RefusedError(ValueError):
    """An input the box doesn't take; the message says why."""


def _encodable(text: str) -> str:
    """Replace lone surrogate halves: they can't be encoded, so nor drawn."""
    return text.encode("utf-8", errors="replace").decode("utf-8")


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


def _oversize_file(name: str, size: int) -> str:
    return (
        f"{name} is {_megabytes(size)}; a file can be at most 2 MB. "
        "Use the decklist registration pdf from Fabrary."
    )


def _file(entry: Mapping[str, object], name: str, size: int) -> ImportItem:
    if not name.lower().endswith(_EXTENSIONS):
        msg = f"{name} is not a PDF or txt file."
        raise _RefusedError(msg)
    encoded = entry.get("data")
    too_long = isinstance(encoded, str) and len(encoded) > _MAX_ENCODED
    data = b""
    if size <= MAX_UPLOAD_BYTES and not too_long:
        unreadable = f"{name} can't be read."
        if not isinstance(encoded, str):
            raise _RefusedError(unreadable)
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as error:
            raise _RefusedError(unreadable) from error
        size = len(data)
    if size > MAX_UPLOAD_BYTES or too_long:
        raise _RefusedError(_oversize_file(name, max(size, MAX_UPLOAD_BYTES + 1)))
    if not data.strip():
        msg = f"{name} is empty."
        raise _RefusedError(msg)
    kind = input_kind(data)
    if name.lower().endswith(".pdf") and kind is not InputKind.PDF:
        msg = f"{name} is not a PDF file."
        raise _RefusedError(msg)
    return ImportItem(kind, name, size, data)


def _paste(entry: Mapping[str, object], size: int) -> ImportItem | None:
    text = entry.get("text")
    if isinstance(text, str):
        text = _encodable(text)
        size = len(text.encode())
    if size > MAX_UPLOAD_BYTES:
        msg = (
            f"The pasted text is {_megabytes(size)}; it can be at most 2 MB, so it "
            "was not added."
        )
        raise _RefusedError(msg)
    if not isinstance(text, str):
        msg = "The pasted text can't be read."
        raise _RefusedError(msg)
    if not text.strip():
        return None
    kind = input_kind(text)
    if kind is InputKind.PDF:
        raise _RefusedError(PDF_PASTED)
    return ImportItem(kind, None, size, text)


def _item(entry: object) -> ImportItem | None:
    """Return the item of one payload entry; ``None`` for a malformed or blank one."""
    if not isinstance(entry, dict):
        return None
    values = cast("dict[str, object]", entry)
    size = values.get("size")
    if not isinstance(size, int) or size < 0:
        return None
    name = values.get("name")
    if isinstance(name, str):
        return _file(values, _encodable(name), size)
    if "text" in values:
        return _paste(values, size)
    return None


def received(items: Sequence[ImportItem], payload: object) -> BoxUpdate:
    """Add the component's payload to the box.

    ``payload`` is a list of ``{"name", "size", "data": base64 | None}`` (a
    file) or ``{"text": str | None, "size"}`` (a paste). A new item replaces the
    one of its kind; a refused one changes nothing and gives a problem.
    """
    box = {item.kind: item for item in items}
    problems: list[str] = []
    entries = cast("list[object]", payload) if isinstance(payload, list) else []
    for entry in entries:
        try:
            item = _item(entry)
        except _RefusedError as error:
            problems.append(str(error))
            continue
        if item is not None:
            box[item.kind] = item
    return BoxUpdate(
        tuple(box[kind] for kind in _ORDER if kind in box), tuple(problems)
    )


@dataclass(frozen=True)
class BoxState:
    """What a list of payload entries leaves in the box.

    ``kept`` are the indexes of the entries the items came from (a later entry
    of a kind replaces an earlier one), in the order of ``items``.
    """

    items: tuple[ImportItem, ...]
    kept: tuple[int, ...]
    problems: tuple[str, ...]


def fill(payload: Sequence[object]) -> BoxState:
    """Return the box after the entries, one by one (``received``)."""
    items: tuple[ImportItem, ...] = ()
    came_from: dict[InputKind, int] = {}
    problems: list[str] = []
    for index, entry in enumerate(payload):
        update = received(items, [entry])
        problems.extend(update.problems)
        for item in update.items:
            if item not in items:
                came_from[item.kind] = index
        items = update.items
    return BoxState(
        items, tuple(came_from[item.kind] for item in items), tuple(problems)
    )
