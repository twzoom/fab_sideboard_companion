"""Tests for the hero focal point review page script."""

import hashlib
import importlib.util
import io
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, unquote

from PIL import Image

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    LEGALITY_FILE,
    hash_file_content,
)
from fab_sideboard_companion.domain import hero_focus
from fab_sideboard_companion.fetch.hero_art import ART_DIR, art_file_name

if TYPE_CHECKING:
    import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "hero_focus_review.py"
FIXTURES = Path(__file__).parents[1] / "fixtures"
_spec = importlib.util.spec_from_file_location("hero_focus_review", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)


def _install(tmp_path: Path) -> str:
    files = {
        CARD_FILE: (FIXTURES / "cards_sample.csv").read_bytes(),
        LEGALITY_FILE: (FIXTURES / "legality_sample.json").read_bytes(),
    }
    sums = hash_file_content(files)
    version = f"vault-2026-11-15-{hashlib.sha256(sums).hexdigest()[:8]}"
    for name, data in {**files, HASH_FILE: sums}.items():
        (tmp_path / version).mkdir(exist_ok=True)
        (tmp_path / version / name).write_bytes(data)
    return version


def _art(path: Path) -> None:
    out = io.BytesIO()
    Image.new("RGB", (422, 314), "red").save(out, "WEBP")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out.getvalue())


def test_page_lists_every_hero_with_art(tmp_path: Path) -> None:
    version = _install(tmp_path)
    everyone = review.entries(tmp_path, version, tmp_path)
    assert everyone == []  # no art saved yet
    _art(tmp_path / ART_DIR / art_file_name("Kano"))
    heroes = review.entries(tmp_path, version, tmp_path)
    assert [hero.name for hero in heroes] == ["Kano"]
    assert heroes[0].focus == hero_focus.focus_of("Kano")
    page = review.build_page(heroes)
    assert "Kano" in page
    assert "Copy table" in page
    assert heroes[0].image in page


def test_page_data_cannot_close_the_script() -> None:
    entry = review.HeroEntry("</script><b>x", "a.webp", (0.5, 0.3))
    page = review.build_page([entry])
    script = page.split("<script>", 1)[1]
    assert script.count("</script>") == 1
    data = re.search(r"const heroes = (\[.*?\]), zoom", script, re.DOTALL)
    assert data is not None
    assert json.loads(data.group(1).replace("<\\/", "</"))[0]["name"] == entry.name


def test_page_starts_from_the_current_table(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(hero_focus.HERO_FOCUS, "Dorinthea", (0.45, 0.29))
    entry = review.HeroEntry("Dorinthea", "a.webp", hero_focus.focus_of("Dorinthea"))
    assert '"focus": [0.45, 0.29]' in review.build_page([entry])


def test_main_without_art_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    version = _install(tmp_path)
    (tmp_path / "VERSION").write_text(version + "\n", encoding="utf-8")
    monkeypatch.setattr(review, "CARDS_DIR", tmp_path)
    assert review.main(["--out", str(tmp_path / "page.html")]) == 1
    assert "no hero art yet" in capsys.readouterr().err
    _art(tmp_path / ART_DIR / art_file_name("Kano"))
    assert review.main(["--out", str(tmp_path / "page.html")]) == 0
    assert (tmp_path / "page.html").is_file()


def test_page_points_at_the_art_from_where_it_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cards = tmp_path / "my cards"
    cards.mkdir()
    version = _install(cards)
    (cards / "VERSION").write_text(version + "\n", encoding="utf-8")
    art = cards / ART_DIR / art_file_name("Kano")
    _art(art)
    monkeypatch.setattr(review, "CARDS_DIR", cards)
    out = tmp_path / "pages" / "page.html"
    out.parent.mkdir()
    assert review.main(["--out", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    data = re.search(r"const heroes = (\[.*?\]), zoom", page, re.DOTALL)
    assert data is not None
    image = json.loads(data.group(1))[0]["image"]
    assert image == f"../my%20cards/{ART_DIR}/{art.name}"
    assert (out.parent / unquote(image)).resolve() == art.resolve()
    assert f'<img src="{image}"' in page
    assert "file:" not in page
    assert str(tmp_path) not in page
    assert tmp_path.as_posix() not in page
    assert quote(tmp_path.as_posix()) not in page


def test_main_reports_art_it_cannot_reach_from_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Windows has no relative path between two drives."""
    version = _install(tmp_path)
    (tmp_path / "VERSION").write_text(version + "\n", encoding="utf-8")
    _art(tmp_path / ART_DIR / art_file_name("Kano"))
    monkeypatch.setattr(review, "CARDS_DIR", tmp_path)

    def other_drive(picture: Path, page_dir: Path) -> str:
        message = "path is on mount 'C:', start on mount 'D:'"
        raise ValueError(message)

    monkeypatch.setattr(review, "picture_url", other_drive)
    assert review.main(["--out", str(tmp_path / "page.html")]) == 1
    assert "hero_focus_review: path is on mount" in capsys.readouterr().err
    assert not (tmp_path / "page.html").exists()


def test_banner_section_shows_the_shared_values() -> None:
    heroes = [review.HeroEntry("Kano", "kano.webp", hero_focus.DEFAULT_FOCUS)]
    page = review.build_page(heroes)
    assert 'id="bcopy"' in page
    assert 'id="bzoom"' in page
    assert f'value="{review.BANNER_ZOOM}"' in page


def test_banner_values_equal_the_web_ones() -> None:
    crop = (Path(__file__).parents[2] / "web/src/frame/heroCrop.ts").read_text("utf-8")
    for name in (
        "BANNER_HEIGHT",
        "BANNER_ZOOM",
        "BANNER_SHOW",
        "BANNER_FACE_X",
        "BANNER_FACE_Y",
        "BANNER_OVERLAP",
    ):
        match = re.search(rf"export const {name} = ([\d.]+);", crop)
        assert match is not None, name
        assert float(match.group(1)) == getattr(review, name), name


def test_page_script_keeps_its_newline_escapes() -> None:
    """A raw newline inside a JS string is a syntax error that kills every handler."""
    heroes = [review.HeroEntry("Kano", "kano.webp", hero_focus.DEFAULT_FOCUS)]
    script = re.search(r"<script>(.*)</script>", review.build_page(heroes), re.DOTALL)
    assert script is not None
    assert "+ ';\\n' +" in script.group(1)


def test_page_data_carries_each_hero_image() -> None:
    """The banner preview draws the chosen hero's art from this."""
    heroes = [review.HeroEntry("Kano", "kano.webp", hero_focus.DEFAULT_FOCUS)]
    page = review.build_page(heroes)
    assert '"image": "kano.webp"' in page
