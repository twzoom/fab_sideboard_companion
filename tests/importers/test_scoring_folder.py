"""Tests for the scoring set's folder: add, load, reports and author keys."""

import json
import traceback
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import paths
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.importers.scoring.folder import (
    MANIFEST_FILE,
    ScoringSetError,
    add_deck,
    author_key,
    load_set,
)
from fab_sideboard_companion.importers.scoring.schema import SourceKind
from tests.importers.scoring_helpers import SINK, cards, read_deck, small_deck

if TYPE_CHECKING:
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase


def test_add_and_load(scoring_db: CardDatabase) -> None:
    key = author_key("Some Author")
    first = add_deck(scoring_db, read_deck(), SourceKind.PDF)
    second = add_deck(scoring_db, read_deck(), SourceKind.CRAWL, author_key=key)
    assert (first.file, second.file) == ("deck-0001.json", "deck-0002.json")
    assert first.card_data == scoring_db.version

    loaded = load_set(scoring_db)
    assert not loaded.problems
    assert [deck.entry for deck in loaded.decks] == [first, second]
    assert loaded.decks[0].deck == small_deck()
    assert loaded.decks[0].decklist.main == {SINK: 3}

    folder = paths.scoring_dir()
    assert (folder / ".gitignore").read_text(encoding="utf-8") == "*\n"
    stored = "".join(file.read_text(encoding="utf-8") for file in folder.iterdir())
    assert "Some" not in stored  # neither the author nor the notes
    assert not list(folder.glob("*.tmp"))


def test_numbers_are_not_reused(scoring_db: CardDatabase, tmp_path: Path) -> None:
    (tmp_path / "deck-0007.json").write_text("{}", encoding="utf-8")
    entry = add_deck(scoring_db, read_deck(), SourceKind.OWN, folder=tmp_path)
    assert entry.file == "deck-0008.json"


def test_only_known_names_go_in(
    scoring_db: CardDatabase, card_db: CardDatabase, tmp_path: Path
) -> None:
    named = small_deck().model_copy(update={"demi_heroes": cards(CardKey("Jane Doe"))})
    with pytest.raises(ScoringSetError, match="Jane Doe"):
        add_deck(scoring_db, read_deck(named), SourceKind.PDF, folder=tmp_path)
    with pytest.raises(ScoringSetError, match="with a version"):
        add_deck(card_db, read_deck(), SourceKind.PDF, folder=tmp_path)
    name = "Jane Doe"  # a traceback shows the code line of the call
    with pytest.raises(ScoringSetError, match="author_key") as raised:
        add_deck(scoring_db, read_deck(), SourceKind.PDF, author_key=name)
    assert name not in "".join(traceback.format_exception(raised.value))
    assert not list(tmp_path.iterdir())


def test_broken_manifest_is_kept(scoring_db: CardDatabase, tmp_path: Path) -> None:
    manifest = tmp_path / MANIFEST_FILE
    manifest.write_text('{"version": 2, "decks": []}', encoding="utf-8")
    for use in (
        lambda: add_deck(scoring_db, read_deck(), SourceKind.PDF, folder=tmp_path),
        lambda: load_set(scoring_db, tmp_path),
    ):
        with pytest.raises(ScoringSetError, match="not valid") as raised:
            use()
        assert raised.value.problems == ("version: Input should be 1",)
    assert manifest.read_text(encoding="utf-8") == '{"version": 2, "decks": []}'
    assert [file.name for file in tmp_path.iterdir()] == [MANIFEST_FILE]


def test_no_set(scoring_db: CardDatabase, tmp_path: Path) -> None:
    with pytest.raises(ScoringSetError, match="no scoring set"):
        load_set(scoring_db, tmp_path)


def test_bad_deck_is_reported(scoring_db: CardDatabase, tmp_path: Path) -> None:
    files = [
        tmp_path
        / add_deck(scoring_db, read_deck(), SourceKind.PDF, folder=tmp_path).file
        for _ in range(6)
    ]
    good = json.loads(files[0].read_text(encoding="utf-8"))
    unknown = json.dumps(good).replace("Sink Below", "Sink Bellow")
    unknown = unknown.replace("Gravy Bones, Shipwrecked Looter", "Sticky Fingers")
    misplaced = good | {"demi_heroes": good["main"]}
    files[1].unlink()
    files[2].write_text("{", encoding="utf-8")
    files[3].write_text(json.dumps(good | {"version": 2}), encoding="utf-8")
    files[4].write_text(unknown, encoding="utf-8")
    files[5].write_text(json.dumps(misplaced), encoding="utf-8")
    (tmp_path / "deck-0099.json").write_text("{}", encoding="utf-8")

    loaded = load_set(scoring_db, tmp_path)
    assert [deck.entry.file for deck in loaded.decks] == ["deck-0001.json"]
    expected = [
        ("deck-0002.json", "can't be read"),
        ("deck-0003.json", "Invalid JSON"),
        ("deck-0004.json", "version: "),
        ("deck-0005.json", "Sticky Fingers is not a hero"),
        ("deck-0005.json", "Sink Bellow (red)"),
        ("deck-0006.json", "demi_heroes: Sink Below (red)"),
        ("deck-0099.json", "not listed"),
    ]
    assert len(loaded.problems) == len(expected)
    for problem, (file, text) in zip(loaded.problems, expected, strict=True):
        assert problem.startswith(f"{file}: ")
        assert text in problem


def test_author_key(tmp_path: Path) -> None:
    key = author_key("Jane Doe")
    assert key == author_key(" jane doe ")
    assert paths.scoring_salt_file().is_file()
    assert not paths.scoring_salt_file().is_relative_to(paths.scoring_dir())
    assert key != author_key("John Doe")
    assert key != author_key("Jane Doe", tmp_path / "other-salt")
    with pytest.raises(ValueError, match="needs an author"):
        author_key(" ")
    paths.scoring_salt_file().write_bytes(b"")
    with pytest.raises(ScoringSetError, match="damaged"):
        author_key("Jane Doe")
