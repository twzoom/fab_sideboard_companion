"""Pydantic models for the official card vault's card data CSV.

``public_card_data.csv`` (cardvault.fabtcg.com, "Download Card Data") has one
row per printing per language. Only English rows are used. Values stay raw:
every stat is a string (``"3"``, ``"X"``, ``"*"``, ``""``) and mapping to domain
types is the job of the mapping module. The header must be exactly
``COLUMNS`` and the rows are strict, so a changed data format fails loudly at
load time. Rows are grouped by ``card_id`` (one per name + pitch); the game
fields of a card's English printings must agree. See ``docs/card_data.md``.
"""

import csv
import io
from collections import defaultdict
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

if TYPE_CHECKING:
    from pathlib import Path

RawPitch = Literal["", "1", "2", "3", "4"]
"""Raw pitch: ``""`` means no pitch; ``"4"`` is purple (``Soul of Existence``)."""

LANGUAGE = "en"
"""The print language whose rows are used."""


DOUBLE_FACED_MARK = "--"
"""In a ``card_id``, joins the two faces of a double-faced or split card."""


class CardDataError(ValueError):
    """The card data is missing pieces, altered, or not in the expected format."""


class RawModel(BaseModel):
    """Base for raw models: strict string fields, frozen, nothing extra."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class RawRow(RawModel):
    """One CSV row (one printing in one language): every column, as a string.

    The field order is the exact CSV header (``COLUMNS``).
    """

    print_id: str
    card_id: str
    print_language: str
    rarity: str
    product_name: str
    set_code: str
    face_1_face_id: str
    face_1_name: str
    face_1_true_name: str
    face_1_thumbnail_large: str
    face_1_artist: str
    face_1_finish_type: str
    face_1_true_pitch: str
    face_1_true_pitch_chi: str
    face_1_true_color: str
    face_1_true_cost: str
    face_1_true_power: str
    face_1_true_defense: str
    face_1_true_life: str
    face_1_true_intellect: str
    face_1_true_typebox: str
    face_1_true_textbox: str
    face_1_true_traitbox: str
    face_1_rules_text: str
    face_1_flavor_text: str
    face_1_typebox: str
    face_1_traitbox: str
    face_1_talents: str
    face_1_classes: str
    face_1_types: str
    face_1_subtypes: str
    face_2_face_id: str
    face_2_name: str
    face_2_true_name: str
    face_2_thumbnail_large: str
    face_2_artist: str
    face_2_finish_type: str
    face_2_true_pitch: str
    face_2_true_pitch_chi: str
    face_2_true_color: str
    face_2_true_cost: str
    face_2_true_power: str
    face_2_true_defense: str
    face_2_true_life: str
    face_2_true_intellect: str
    face_2_true_typebox: str
    face_2_true_textbox: str
    face_2_true_traitbox: str
    face_2_rules_text: str
    face_2_flavor_text: str
    face_2_typebox: str
    face_2_traitbox: str
    face_2_talents: str
    face_2_classes: str
    face_2_types: str
    face_2_subtypes: str


COLUMNS = tuple(RawRow.model_fields)
"""The exact header of ``public_card_data.csv``."""


class RawFace(RawModel):
    """The game fields of one face, the same on every English printing.

    ``typebox`` is the printed type line (``"Mechanologist Action -
    Construct"``, ``"Comet Storm||Shock"`` halves split by ``||``);
    ``textbox`` the text without reminder text, keywords in ``**bold**``.
    ``talents`` ... ``subtypes`` are the vault's own type columns (``;``
    lists); mapping reads the type line instead (the columns miss words on a
    few cards, see ``docs/card_data.md``).
    """

    name: str
    pitch: RawPitch
    cost: str
    power: str
    defense: str
    life: str
    intellect: str
    typebox: str
    textbox: str
    traitbox: str
    talents: tuple[str, ...]
    classes: tuple[str, ...]
    types: tuple[str, ...]
    subtypes: tuple[str, ...]


class RawPrinting(RawModel):
    """One English printing: its rarity, product and front image link.

    ``image_url`` is the vault's ``face_1_thumbnail_large`` (the whole card).
    """

    rarity: str
    product_name: str
    image_url: str


class RawCard(RawModel):
    """One vault card (``card_id``): its face(s) and English printings.

    ``back`` is the other face of a double-faced card (a ``--`` card id with a
    second face); split cards (``Comet Storm||Shock``) have none. A second face
    on other card ids is a back-to-back printing (young heroes, tokens) and is
    not kept.
    """

    card_id: str
    front: RawFace
    back: RawFace | None
    printings: tuple[RawPrinting, ...]

    @property
    def rarities(self) -> frozenset[str]:
        """Rarities of the English printings (``common``, ``majestic``, ...)."""
        return frozenset(printing.rarity for printing in self.printings)

    @property
    def product_names(self) -> frozenset[str]:
        """Product names of the English printings (``Part the Mistveil``, ...)."""
        return frozenset(printing.product_name for printing in self.printings)


def _split(value: str) -> tuple[str, ...]:
    return tuple(part for part in value.split(";") if part)


def _face(row: RawRow, number: int) -> RawFace:
    def get(column: str) -> str:
        return getattr(row, f"face_{number}_{column}")

    return RawFace.model_validate(
        {
            "name": get("true_name"),
            "pitch": get("true_pitch"),
            "cost": get("true_cost"),
            "power": get("true_power"),
            "defense": get("true_defense"),
            "life": get("true_life"),
            "intellect": get("true_intellect"),
            "typebox": get("true_typebox"),
            "textbox": get("true_textbox"),
            "traitbox": get("true_traitbox"),
            "talents": _split(get("talents")),
            "classes": _split(get("classes")),
            "types": _split(get("types")),
            "subtypes": _split(get("subtypes")),
        }
    )


def _same(card_id: str, what: str, faces: list[RawFace]) -> RawFace:
    first = faces[0]
    for other in faces[1:]:
        if other != first:
            fields = sorted(
                name
                for name in RawFace.model_fields
                if getattr(other, name) != getattr(first, name)
            )
            msg = (
                f"card {card_id!r}: the {what} differs between English "
                f"printings in {', '.join(fields)}"
            )
            raise CardDataError(msg)
    return first


def _group(card_id: str, rows: list[RawRow]) -> RawCard:
    where = f"card {card_id!r}"
    try:
        front = _same(card_id, "front face", [_face(row, 1) for row in rows])
        back = None
        if DOUBLE_FACED_MARK in card_id and any(row.face_2_true_name for row in rows):
            back = _same(card_id, "back face", [_face(row, 2) for row in rows])
    except ValidationError as error:
        msg = f"{where}: {error}"
        raise CardDataError(msg) from error
    printings = tuple(
        RawPrinting(
            rarity=row.rarity,
            product_name=row.product_name,
            image_url=row.face_1_thumbnail_large,
        )
        for row in rows
    )
    return RawCard(card_id=card_id, front=front, back=back, printings=printings)


def parse_raw_cards(text: str) -> list[RawCard]:
    """Parse the CSV text into raw cards, one per ``card_id``, sorted by id.

    Only English rows are read; a card without one is left out.

    Raises:
        CardDataError: if the header is not ``COLUMNS``, a row is malformed,
            or a card's English printings disagree on a game field.

    """
    # ``newline=None``: a line break in a cell is ``\n`` whether the text was read
    # from the file or decoded from the download (the mapping reads line starts).
    reader = csv.reader(io.StringIO(text, newline=None), strict=True)
    try:
        header = tuple(next(reader, ()))
        if header != COLUMNS:
            missing = sorted(set(COLUMNS) - set(header))
            extra = sorted(set(header) - set(COLUMNS))
            msg = (
                "card data CSV header is not the expected one "
                f"(missing: {missing}, unexpected: {extra}, or a different order)"
            )
            raise CardDataError(msg)
        rows: dict[str, list[RawRow]] = defaultdict(list)
        for values in reader:
            if len(values) != len(COLUMNS):
                msg = (
                    f"card data CSV line {reader.line_num}: {len(values)} "
                    f"fields, expected {len(COLUMNS)}"
                )
                raise CardDataError(msg)
            if values[2] != LANGUAGE:
                continue
            # Every value is a string, so a row always validates; the game
            # fields are checked when a card's rows are grouped.
            row = RawRow.model_validate(dict(zip(COLUMNS, values, strict=True)))
            rows[values[1]].append(row)
    except csv.Error as error:
        msg = f"card data CSV line {reader.line_num}: {error}"
        raise CardDataError(msg) from error
    return [_group(card_id, rows[card_id]) for card_id in sorted(rows)]


def load_raw_cards(path: Path) -> list[RawCard]:
    """Read and parse a ``public_card_data.csv`` file (UTF-8).

    Raises:
        CardDataError: see ``parse_raw_cards``; also on invalid UTF-8.

    """
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        msg = f"{path}: not UTF-8: {error}"
        raise CardDataError(msg) from error
    return parse_raw_cards(text)
