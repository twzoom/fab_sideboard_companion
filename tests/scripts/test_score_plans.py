"""Tests for the script that scores the plan generators."""

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

from fab_sideboard_companion import paths
from fab_sideboard_companion.cards.database import CardDatabase, CardDataMissingError
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from fab_sideboard_companion.importers.scoring.folder import (
    MANIFEST_FILE,
    add_deck,
    author_key,
)
from fab_sideboard_companion.importers.scoring.reading import ReadDeck
from fab_sideboard_companion.importers.scoring.schema import (
    CardCount,
    ScoringDeck,
    ScoringMatchup,
    SourceKind,
    Split,
    SplitKind,
)

SCRIPT = Path(__file__).parents[2] / "scripts" / "score_plans.py"
_spec = importlib.util.spec_from_file_location("score_plans", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

VERSION = "vault-2026-01-02-0123abcd"


def _cards(name: str, pitch: Pitch, count: int) -> tuple[CardCount, ...]:
    return (CardCount(card=CardKey(name, pitch), count=count),)


def _deck(main: int) -> ReadDeck:
    side = _cards("Glistening Steelblade", Pitch.YELLOW, 2)
    out = _cards("Sink Below", Pitch.RED, 2)
    gravy = CardKey("Gravy Bones, Shipwrecked Looter")
    deck = ScoringDeck(
        version=1,
        split=Split(kind=SplitKind.EXACT),
        main=_cards("Sink Below", Pitch.RED, main),
        side_cards=side,
        matchups=(
            ScoringMatchup(
                opponent=gravy, deck_size=main, cards_in=side, cards_out=out
            ),
        ),
    )
    hero = CardKey("Dorinthea Ironsong")
    return ReadDeck(hero, Format.CC, dt.date(2026, 1, 5), deck)


@pytest.fixture
def scoring_set(card_db: CardDatabase, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fill the isolated scoring folder with 12 decks of 12 authors."""
    database = CardDatabase({card.key: card for card in card_db}, version=VERSION)
    for number in range(12):
        key = author_key(f"Author {number}")
        add_deck(database, _deck(2 + number), SourceKind.CRAWL, author_key=key)
    monkeypatch.setattr(script, "installed_version", lambda: VERSION)

    def load(_version: str) -> CardDatabase:
        return database

    monkeypatch.setattr(script.CardDatabase, "load", load)
    return paths.scoring_dir()


def _reports(folder: Path) -> dict[str, bytes]:
    return {
        file.stem: file.read_bytes()
        for file in folder.glob("report-*")
        if file.suffix == ".md"
    }


def test_two_runs_write_the_same_reports(
    scoring_set: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert script.main([]) == 0
    out = capsys.readouterr().out
    first = _reports(scoring_set)
    assert set(first) == {f"report-{n}" for n in ("nothing", "random", "similar")}
    assert "nothing: " in out
    assert "precision / recall of cards in - / 0.0%" in out
    assert script.main([]) == 0
    assert _reports(scoring_set) == first
    manifest = json.loads((scoring_set / MANIFEST_FILE).read_text(encoding="utf-8"))
    keys = [entry["author_key"] for entry in manifest["decks"]]
    assert all(keys)
    for text in first.values():
        assert not any(key.encode() in text for key in keys)


def test_options_name_the_report(scoring_set: Path) -> None:
    options = ["--generator", "similar", "--held-back", "--all-splits"]
    assert script.main(options) == 0
    assert set(_reports(scoring_set)) == {"report-similar-held-back-all-splits"}


def test_missing_set_or_card_data(
    scoring_set: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert script.main(["--folder", str(tmp_path / "none")]) == 1
    assert "no scoring set" in capsys.readouterr().err.lower()

    def missing() -> str:
        msg = "run just fetch-cards"
        raise CardDataMissingError(msg)

    monkeypatch.setattr(script, "installed_version", missing)
    assert script.main([]) == 1
    assert "fetch-cards" in capsys.readouterr().err


def test_a_deck_that_does_not_load_is_named(
    scoring_set: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (scoring_set / "deck-0003.json").unlink()
    assert script.main(["--generator", "nothing"]) == 0
    assert "Not used: deck-0003.json" in capsys.readouterr().err
