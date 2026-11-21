"""Real Fabrary export cases: every PDF and its card list txt against expected results.

A case is ``tests/fixtures/fabrary/cases/<deck>_<grid>_<pitch style>.pdf``, the
deck's card list txt ``<deck>.txt`` and ``<pdf stem>.expected.json``
(``docs/fabrary.md``). Each runs as ``pdf`` (the PDF alone) and ``pdf+txt``.
"""

from pathlib import Path
from typing import TYPE_CHECKING, Self

import pytest
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.importers import ImportFailed, build_deck, parse_exports

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

CASES_DIR = Path(__file__).parents[1] / "fixtures" / "fabrary" / "cases"
MODES = ("pdf", "pdf+txt")
EXPECTED_SUFFIX = ".expected.json"

IMAGE_LINE = "the card name is printed as an image"
IMAGE_CAUSE = (
    "a matchup change line names a card by an image (Riches of Trōpal-Dhani or "
    "Twelve Petal Kāṣāya): `_MatchupParser.change` rejects every image"
)
HERO_IMAGE = (
    (
        "the hero name is an image (a Greek letter): the sheet parser reads an empty Hero field"
    ),
    "empty Hero field",
)
GOLDFIN_ALONE = (
    (
        "the pitchless Goldfin Harpoon is put in the yellow column: its 'white or red' pitch is chosen wrong"
    ),
    "'Goldfin Harpoon' is listed in the yellow column",
)
GOLDFIN_TOGETHER = (
    "the pitchless Goldfin Harpoon is read as yellow (see the PDF-alone case)",
    "Goldfin Harpoon (yellow): decklist registration pdf 1, card list txt 0",
)
ZEN_ALONE = (
    f"{IMAGE_CAUSE}; it fails before the Living Legend check can ask for the txt",
    IMAGE_LINE,
)
IMAGE = (IMAGE_CAUSE, IMAGE_LINE)
XFAILS: dict[tuple[str, str], tuple[str, str]] = {
    ("alpha01_standard_dots", "pdf"): HERO_IMAGE,
    ("alpha01_standard_dots", "pdf+txt"): HERO_IMAGE,
    ("gravy_standard_text", "pdf"): IMAGE,
    ("gravy_standard_text", "pdf+txt"): IMAGE,
    ("levia_dense_text", "pdf"): IMAGE,
    ("levia_dense_text", "pdf+txt"): IMAGE,
    ("levia_standard_dots", "pdf"): IMAGE,
    ("levia_standard_dots", "pdf+txt"): IMAGE,
    ("marlynn_dense_dots", "pdf"): GOLDFIN_ALONE,
    ("marlynn_dense_dots", "pdf+txt"): GOLDFIN_TOGETHER,
    ("puffin_standard_dots", "pdf"): IMAGE,
    ("puffin_standard_dots", "pdf+txt"): IMAGE,
    ("zen_dense_text", "pdf"): ZEN_ALONE,
    ("zen_dense_text", "pdf+txt"): IMAGE,
    ("zyggy_dense_dots", "pdf"): IMAGE,
    ("zyggy_dense_dots", "pdf+txt"): IMAGE,
    ("zyggy_standard_text", "pdf"): IMAGE,
    ("zyggy_standard_text", "pdf+txt"): IMAGE,
}
"""(pdf stem, mode) -> (cause, actual error substring) of each case that fails today.

The single place that marks cases as expected failures; strict, so a fix that
makes one pass fails the run and its entry is removed. The error substring is
checked, so a case that starts failing differently is noticed too.
"""


class Outcome(BaseModel):
    """What one input combination gives: a deck's facts, or the expected error."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    imports: bool
    hero: str | None = None
    format: Format | None = None
    card_total: int | None = None
    matchups: int | None = None
    error: str | None = None

    @model_validator(mode="after")
    def _fields_fit_outcome(self) -> Self:
        facts = (self.hero, self.format, self.card_total, self.matchups)
        if self.imports and (self.error is not None or None in facts):
            msg = "an importing case has hero, format, card_total and matchups"
            raise ValueError(msg)
        if not self.imports and (
            self.error is None or any(fact is not None for fact in facts)
        ):
            msg = "a failing case has only error (a substring of the message)"
            raise ValueError(msg)
        return self


class Expected(BaseModel):
    """The expected-results file of one PDF: an outcome per input combination."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    pdf: Outcome
    pdf_txt: Outcome = Field(alias="pdf+txt")

    def outcome(self, mode: str) -> Outcome:
        """Return the outcome of ``mode`` (one of ``MODES``)."""
        return self.pdf if mode == "pdf" else self.pdf_txt


def _txt_stem(pdf_stem: str) -> str:
    """Return the stem of a PDF's deck txt: its name before the first underscore."""
    return pdf_stem.split("_", maxsplit=1)[0]


def _case_params() -> list[object]:
    params: list[object] = []
    for path in sorted(CASES_DIR.glob(f"*{EXPECTED_SUFFIX}")):
        stem = path.name.removesuffix(EXPECTED_SUFFIX)
        expected = Expected.model_validate_json(path.read_text(encoding="utf-8"))
        for mode in MODES:
            marks = []
            if (stem, mode) in XFAILS:
                cause, _ = XFAILS[stem, mode]
                marks.append(
                    pytest.mark.xfail(
                        strict=True,
                        raises=(ImportFailed, AssertionError),
                        reason=cause,
                    )
                )
            params.append(
                pytest.param(
                    stem, mode, expected.outcome(mode), marks=marks, id=f"{stem}-{mode}"
                )
            )
    return params


def test_every_case_has_expected_results() -> None:
    """PDFs, deck txts and expected-results files pair up, and the files parse."""
    pdfs = {path.stem for path in CASES_DIR.glob("*.pdf")}
    texts = {path.stem for path in CASES_DIR.glob("*.txt")}
    expected = {
        path.name.removesuffix(EXPECTED_SUFFIX)
        for path in CASES_DIR.glob(f"*{EXPECTED_SUFFIX}")
    }
    problems = [f"{stem}.pdf has no expected-results file" for stem in pdfs - expected]
    problems += [f"{stem}{EXPECTED_SUFFIX} has no pdf" for stem in expected - pdfs]
    problems += [
        f"{stem}.pdf has no {_txt_stem(stem)}.txt"
        for stem in pdfs
        if _txt_stem(stem) not in texts
    ]
    used = {_txt_stem(stem) for stem in pdfs}
    problems += [f"{stem}.txt is used by no pdf" for stem in texts - used]
    stale = {stem for stem, _ in XFAILS} - pdfs
    problems += [f"XFAILS names {stem}, which is no case" for stem in stale]
    assert not sorted(problems)


@pytest.mark.slow
@pytest.mark.parametrize(("stem", "mode", "outcome"), _case_params())
def test_case(
    pinned_card_db: CardDatabase, stem: str, mode: str, outcome: Outcome
) -> None:
    """Import the case through the facade and compare it with its expected results."""
    pdf = CASES_DIR / f"{stem}.pdf"
    text = None
    if mode == "pdf+txt":
        text = (CASES_DIR / f"{_txt_stem(stem)}.txt").read_text(encoding="utf-8")
    if not outcome.imports:
        with pytest.raises(ImportFailed) as failed:
            parse_exports(pinned_card_db, text=text, pdf=pdf)
        assert outcome.error is not None
        messages = (str(failed.value), *failed.value.problems)
        assert any(outcome.error in message for message in messages)
        return
    try:
        parsed = parse_exports(pinned_card_db, text=text, pdf=pdf)
        deck = build_deck(pinned_card_db, parsed)
    except ImportFailed as error:
        _, actual = XFAILS.get((stem, mode), ("", ""))
        messages = (str(error), *error.problems)
        assert not actual or any(actual in message for message in messages), (
            "failed differently than recorded in XFAILS"
        )
        raise
    assert parsed.pdf is not None
    assert parsed.hero_key.name == outcome.hero
    assert deck.format == outcome.format
    assert deck.decklist.decklist_total == outcome.card_total
    assert len(parsed.pdf.matchups) == outcome.matchups
