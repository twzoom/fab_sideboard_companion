"""Pydantic models that mirror the raw ``card.json`` of the pinned card data set.

Values stay raw: every stat is a string (``"3"``, ``"X"``, ``"*"``, ``""``) and
mapping to domain types is the job of the mapping module. Unknown fields are
ignored, but the fields we rely on are required and strict, so a changed data
format fails loudly at load time. See ``docs/card_data.md`` for the encoding.
"""

import json
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

if TYPE_CHECKING:
    from pathlib import Path

RawPitch = Literal["", "1", "2", "3", "4"]
"""Raw pitch: ``""`` means no pitch; ``"4"`` (purple) is accepted but unused in v8.2.0."""


class RawModel(BaseModel):
    """Base for raw models: strict types, unknown fields ignored."""

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)


class RawDoubleSidedInfo(RawModel):
    """Link from a printing to the other face of a double-faced card.

    ``other_face_unique_id`` is a *printing* id. Only ``is_DFC`` pairs flip;
    only trust the pointer on the front printing.
    """

    other_face_unique_id: str
    is_front: bool
    is_dfc: bool = Field(alias="is_DFC")


class RawPrinting(RawModel):
    """One printing (set, foiling, art) of a card."""

    unique_id: str
    id: str
    set_id: str
    double_sided_card_info: list[RawDoubleSidedInfo] = Field(default_factory=list)


class RawCard(RawModel):
    """One card: a name and pitch, with its printings nested."""

    unique_id: str
    name: str
    pitch: RawPitch = ""
    color: str = ""
    cost: str = ""
    power: str = ""
    defense: str = ""
    health: str = ""
    intelligence: str = ""
    arcane: str = ""
    types: list[str]
    traits: list[str] = Field(default_factory=list)
    card_keywords: list[str] = Field(default_factory=list)
    type_text: str = ""
    cc_legal: bool
    cc_banned: bool
    cc_living_legend: bool
    cc_suspended: bool
    silver_age_legal: bool
    silver_age_banned: bool
    printings: list[RawPrinting]


_CARDS_ADAPTER = TypeAdapter(list[RawCard])


def parse_raw_cards(data: object) -> list[RawCard]:
    """Validate decoded JSON (a list of card objects) into raw cards."""
    return _CARDS_ADAPTER.validate_python(data)


def load_raw_cards(path: Path) -> list[RawCard]:
    """Read and validate a ``card.json`` file.

    Raises:
        pydantic.ValidationError: if the data does not match the schema.

    """
    with path.open(encoding="utf-8") as file:
        return parse_raw_cards(json.load(file))
