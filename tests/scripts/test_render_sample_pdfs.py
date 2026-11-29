"""Tests for the sample PDF script (the render needs card data and Pango)."""

import datetime as dt
import importlib.util
import io
import os
from pathlib import Path
from typing import TYPE_CHECKING

import pdfplumber
import pytest

from fab_sideboard_companion.cards.database import (
    CardDataMissingError,
    installed_version,
)
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_NICKNAMES,
    HeroNamer,
)
from tests.factories import no_card_data

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

SCRIPT = Path(__file__).parents[2] / "scripts" / "render_sample_pdfs.py"
_spec = importlib.util.spec_from_file_location("render_sample_pdfs", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
render_sample_pdfs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render_sample_pdfs)


def test_reads_the_fixture_exports() -> None:
    assert render_sample_pdfs.DECK_TEXT.is_file()
    assert render_sample_pdfs.DECK_PDF.is_file()


def test_missing_card_data_names_the_fetch_script(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        render_sample_pdfs,
        "installed_version",
        lambda: installed_version(tmp_path),
    )
    assert render_sample_pdfs.main(["--out", str(tmp_path / "out")]) == 1
    assert "scripts/fetch_cards.py" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.slow
def test_main_renders_both_pitch_displays(
    pinned_card_db: CardDatabase,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    try:
        installed_version()
    except CardDataMissingError:
        no_card_data()
    assert render_sample_pdfs.main(["--out", str(tmp_path)]) == 0
    report = capsys.readouterr().out
    legal = pinned_card_db.heroes(Format.CC)
    heroes = legal[: len(render_sample_pdfs.PLANS)]
    nicknamed, custom = render_sample_pdfs.SAMPLE_NICKNAME
    assert nicknamed in {card.key.name for card in heroes}
    namer = HeroNamer(
        legal,
        DEFAULT_HERO_NICKNAMES.with_nickname(
            nicknamed, custom, (card.key.name for card in legal)
        ),
        dt.datetime.now().astimezone().date(),
    )
    for name in ("words.pdf", "dots.pdf"):
        assert name in report
        data = (tmp_path / name).read_bytes()
        with pdfplumber.open(io.BytesIO(data)) as document:
            text = " ".join(page.extract_text() for page in document.pages)
        assert "NEEDS ATTENTION" in text
        assert "arcane barrier:" in text
        # Headings are the app's labels. One may wrap: look for its first word.
        for hero in heroes:
            assert namer.label(hero.key.name).split()[0] in text
        # A prefilled nickname, the script's own one and a short name.
        for label in ("Slippy", custom.split()[0], "Betsy"):
            assert label in text
        # No full name where a label belongs: two headings and the footer's hero.
        assert "Showstopper" not in text
        assert "Skin in the Game" not in text
        assert "Zyggy" in text
        assert "Zyggy Starlight" not in text
    # The sample deck lives in its own temporary database.
    assert not Path(os.environ["FAB_SIDEBOARD_DB"]).exists()
