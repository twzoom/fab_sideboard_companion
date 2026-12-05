"""Compare the sheet's decklist with a card list txt of the same deck."""

from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.importers.fabrary.name_images import (
    normalize_name,
    printed_as_text,
)
from fab_sideboard_companion.importers.fabrary.pdf.sheet import ELLIPSES

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fab_sideboard_companion.importers.fabrary.pdf.models import (
        FabraryPdfExport,
        PdfCardLine,
    )
    from fab_sideboard_companion.importers.fabrary.text import FabraryTextExport


class DecklistDifference(BaseModel):
    """A name whose count differs between the PDF sheet and the card list txt.

    ``pitches`` are the pitches compared together: the PDF's "white or red"
    column and equipment table are compared with the card list txt's white and
    red versions of the name at once.
    """

    model_config = ConfigDict(frozen=True, strict=True)

    name: str
    pitches: tuple[Pitch, ...]
    pdf_count: int
    text_count: int

    def __str__(self) -> str:
        """Return e.g. ``"Sink Below (white or red): decklist registration pdf 3, card list txt 2"``."""
        colors = " or ".join(pitch.name.lower() for pitch in self.pitches)
        return (
            f"{self.name} ({colors}): decklist registration pdf {self.pdf_count}, card list txt "
            f"{self.text_count}"
        )


class DecklistComparison(BaseModel):
    """The result of ``compare_decklists``; ``matches`` when nothing differs."""

    model_config = ConfigDict(frozen=True, strict=True)

    pdf_hero: str
    text_hero: str
    differences: tuple[DecklistDifference, ...]

    @property
    def matches(self) -> bool:
        """Return whether hero and every count agree."""
        return self.pdf_hero == self.text_hero and not self.differences

    def messages(self) -> tuple[str, ...]:
        """Return one readable line per difference (hero first)."""
        hero = (
            ()
            if self.pdf_hero == self.text_hero
            else (
                f"hero: decklist registration pdf {self.pdf_hero!r}, card list txt {self.text_hero!r}",
            )
        )
        return hero + tuple(str(difference) for difference in self.differences)


IMAGE_NAME = "(a name printed as an image)"
"""How ``compare_decklists`` names a sheet entry drawn as an image that
matches no single card list txt name (with its reading, if any)."""

_Bucket = tuple[str, tuple[Pitch, ...]]


def _pictured_key(
    line: PdfCardLine,
    pitches: tuple[Pitch, ...],
    text_keys: Iterable[_Bucket],
    printed: set[_Bucket],
) -> _Bucket:
    """Return the card list txt name a sheet entry drawn as an image stands for."""
    names = [
        (name, bucket)
        for name, bucket in text_keys
        if bucket == pitches
        and not printed_as_text(name)
        and (name, bucket) not in printed
    ]
    if line.image_text is not None:
        reading = normalize_name(line.image_text)
        names = [key for key in names if normalize_name(key[0]) == reading]
    if len(names) == 1:
        return names[0]
    if line.image_text is None:
        return IMAGE_NAME, pitches
    return f"{IMAGE_NAME.removesuffix(')')} reading {line.image_text!r})", pitches


def _bucket(pitch: Pitch) -> tuple[Pitch, ...]:
    if pitch in {Pitch.WHITE, Pitch.RED}:
        return (Pitch.WHITE, Pitch.RED)
    return (pitch,)


def _pdf_hero(pdf: FabraryPdfExport, text_hero: str) -> str:
    """Return the PDF's hero name for the comparison with the txt's.

    A hero drawn as an image is the txt's hero when its reading equals it
    after ``normalize_name`` (and the PDF font can't print it); unread, the
    txt's hero (as sheet images do); a reading that doesn't fit is shown.
    """
    if pdf.hero_image_box is None:
        return pdf.hero
    reading = pdf.hero_image_text
    if reading is None:
        return text_hero
    if not printed_as_text(text_hero) and normalize_name(reading) == normalize_name(
        text_hero
    ):
        return text_hero
    return f"{IMAGE_NAME.removesuffix(')')} reading {reading!r})"


def compare_decklists(
    pdf: FabraryPdfExport, text: FabraryTextExport
) -> DecklistComparison:
    """Compare the PDF's page-1 decklist with a card list txt of the same deck.

    White and red versions of a name are compared together (the PDF can't
    tell them apart), as are equipment entries. A PDF name that may be cut
    matches the same text name, else the one text name starting with it
    (dots removed, same pitches); with none or several it is reported as
    printed. A name printed as an image (``name_as_image``) matches the
    text names (same pitches) that the PDF font can't print and the sheet
    doesn't list as text; when it was read (``image_text``) only one whose
    ``normalize_name`` equals the reading's. With exactly one match it is
    that name, else it is reported as ``IMAGE_NAME`` (with the reading). It
    never raises: the caller decides what a mismatch means.
    """
    counts: dict[tuple[str, tuple[Pitch, ...]], list[int]] = {}
    for card in text.lines:
        key = (card.key.name, _bucket(card.key.pitch))
        counts.setdefault(key, [0, 0])[1] += card.count
    text_keys = list(counts)
    printed = {
        (line.name, _bucket(line.column.pitches[-1]))
        for line in pdf.lines
        if not line.name_as_image
    }
    for line in pdf.lines:
        key = (line.name, _bucket(line.column.pitches[-1]))
        if line.name_as_image:
            key = _pictured_key(line, key[1], text_keys, printed)
        elif line.truncated and key not in counts:
            prefix = line.name
            for ellipsis in ELLIPSES:
                prefix = prefix.removesuffix(ellipsis)
            starts = [
                (name, pitches)
                for name, pitches in text_keys
                if pitches == key[1] and name.startswith(prefix)
            ]
            if len(starts) == 1:
                key = starts[0]
        counts.setdefault(key, [0, 0])[0] += line.count
    differences = tuple(
        DecklistDifference(
            name=name, pitches=pitches, pdf_count=pdf_count, text_count=text_count
        )
        for (name, pitches), (pdf_count, text_count) in sorted(counts.items())
        if pdf_count != text_count
    )
    return DecklistComparison(
        pdf_hero=_pdf_hero(pdf, text.hero),
        text_hero=text.hero,
        differences=differences,
    )
