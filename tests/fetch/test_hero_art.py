"""Tests for the hero art download (no network: images are made in memory)."""

import csv
import hashlib
import io
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest
from PIL import Image, features

from fab_sideboard_companion.cards.database import (
    CARD_FILE,
    HASH_FILE,
    LEGALITY_FILE,
    CardDatabase,
    hash_file_content,
)
from fab_sideboard_companion.cards.review import UnreviewedTerms
from fab_sideboard_companion.cards.schema import RawPrinting, load_raw_cards
from fab_sideboard_companion.domain import hero_focus
from fab_sideboard_companion.fetch import cards_fetch, hero_art
from fab_sideboard_companion.fetch.hero_art import ArtError, ArtReport, NoAnswerError

if TYPE_CHECKING:
    from collections.abc import Callable

FIXTURES = Path(__file__).parents[1] / "fixtures"
_NOTHING = cards_fetch.FetchResult(
    "vault-x", CardDatabase({}, version="vault-x"), [], UnreviewedTerms()
)
"""A fetch of no cards."""
HOST = f"https://{hero_art.IMAGE_HOST}/media/cards/large/"


def _printing(stem: str) -> RawPrinting:
    return RawPrinting(
        rarity="common", product_name="P", image_url=f"{HOST}{stem}.webp"
    )


def _card_image(width: int = 546, height: int = 763) -> bytes:
    """Return a card image whose art box is red and whose frame is blue."""
    image = Image.new("RGB", (width, height), "blue")
    scale = width / 546
    left, top, right, bottom = (round(v * scale) for v in hero_art.ART_BOX)
    image.paste("red", (left, top, right, bottom))
    out = io.BytesIO()
    image.save(out, "WEBP")
    return out.getvalue()


def _install(tmp_path: Path, *, blank_urls: bool = False) -> tuple[Path, str]:
    """Install the sample card data in ``tmp_path``; return it and its version."""
    content = (FIXTURES / "cards_sample.csv").read_bytes()
    if blank_urls:
        rows = list(csv.DictReader(io.StringIO(content.decode(), newline="")))
        for row in rows:
            row["face_1_thumbnail_large"] = ""
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        content = out.getvalue().encode()
    files = {
        CARD_FILE: content,
        LEGALITY_FILE: (FIXTURES / "legality_sample.json").read_bytes(),
    }
    sums = hash_file_content(files)
    version = f"vault-2026-11-15-{hashlib.sha256(sums).hexdigest()[:8]}"
    for name, data in {**files, HASH_FILE: sums}.items():
        (tmp_path / version).mkdir(exist_ok=True)
        (tmp_path / version / name).write_bytes(data)
    return tmp_path, version


def _fetch_art(
    cards_dir: Path, version: str, get: Callable[[str], bytes] | None = None
) -> ArtReport:
    raws = load_raw_cards(cards_dir / version / CARD_FILE)
    return hero_art.fetch_hero_art(
        cards_dir, CardDatabase.load(version, cards_dir), raws, get
    )


def _heroes(tmp_path: Path, version: str) -> list[str]:
    database = CardDatabase.load(version, tmp_path)
    return sorted(
        card.key.name
        for card in database
        if (card.is_hero or card.is_demi_hero) and not card.is_back_face
    )


def test_prefers_plain_stem() -> None:
    printings = [_printing("LSS025-RF"), _printing("LSS025"), _printing("LSS025-CF")]
    assert hero_art.pick_image_url(printings) == f"{HOST}LSS025.webp"


def test_falls_back_to_first_printing() -> None:
    printings = [_printing("MST002-RF"), _printing("MST002-CF")]
    assert hero_art.pick_image_url(printings) == f"{HOST}MST002-RF.webp"


def test_printing_without_url_gives_none() -> None:
    printing = RawPrinting(rarity="r", product_name="p", image_url="")
    assert hero_art.pick_image_url([printing]) is None
    assert hero_art.pick_image_url([]) is None


def test_hero_without_url_is_reported(tmp_path: Path) -> None:
    cards_dir, version = _install(tmp_path, blank_urls=True)
    heroes = _heroes(cards_dir, version)

    def get(_url: str) -> bytes:
        raise AssertionError

    report = _fetch_art(cards_dir, version, get)
    assert report.saved == 0
    assert [hero for hero, _ in report.failed] == heroes
    assert all("no image link" in reason for _, reason in report.failed)


def test_file_names_are_unique_for_same_slug() -> None:
    first = hero_art.art_file_name("Ruu, Di Gem Keeper")
    second = hero_art.art_file_name("Ruu Di Gem Keeper")
    assert first != second
    assert first.endswith(".webp")
    assert "/" not in first


def test_crop_is_the_art_box() -> None:
    art = Image.open(io.BytesIO(hero_art.crop_art(_card_image())))
    assert art.size == (422, 314)
    red, _green, blue = art.convert("RGB").tobytes()[:3]  # the first pixel
    assert red > 150  # webp is lossy
    assert blue < 100


def test_crop_scales_with_width() -> None:
    art = Image.open(io.BytesIO(hero_art.crop_art(_card_image(556, 776))))
    assert abs(art.width - 422 * 556 / 546) <= 1


@pytest.mark.parametrize("size", [(300, 419), (546, 546), (900, 1257)])
def test_wrong_size_is_reported(size: tuple[int, int]) -> None:
    with pytest.raises(ArtError, match="not a card"):
        hero_art.crop_art(_card_image(*size))


def test_not_an_image_is_reported() -> None:
    with pytest.raises(ArtError, match="not a usable image"):
        hero_art.crop_art(b"<html>nope</html>")


def test_damaged_png_is_reported() -> None:
    out = io.BytesIO()
    # Uncompressed, so the data fills several chunks.
    Image.new("RGB", (546, 763)).save(out, "PNG", compress_level=0)
    data = out.getvalue()
    at = data.index(b"IDAT", data.index(b"IDAT") + 4)
    # It opens; Pillow raises a SyntaxError only when it reads the second chunk.
    with pytest.raises(ArtError, match="not a usable image"):
        hero_art.crop_art(data[:at] + b"\x00\x01\x02\x03" + data[at + 4 :])


def test_webp_is_available() -> None:
    assert features.check("webp")


def _download(url: str) -> bytes:
    with hero_art.image_client() as client:
        return hero_art.download_image(url, client)


@pytest.mark.parametrize("url", ["https://[broken/a.webp", "", "a.webp"])
def test_malformed_address_is_refused(url: str) -> None:
    with pytest.raises(ArtError, match="image host"):
        _download(url)
    printing = RawPrinting(rarity="common", product_name="P", image_url=url)
    assert hero_art.pick_image_url([printing]) == (url or None)


def test_address_httpx_refuses_is_reported() -> None:
    with pytest.raises(ArtError, match="could not be downloaded"):
        _download(f"{HOST}a\x00.webp")


def test_foreign_host_refused() -> None:
    with pytest.raises(ArtError, match="image host"):
        _download("https://example.com/a.webp")
    with pytest.raises(ArtError, match="image host"):
        _download(f"http://{hero_art.IMAGE_HOST}/a.webp")


def _client(handler: httpx.MockTransport) -> type[httpx.Client]:
    real = httpx.Client

    class Mocked(real):  # type: ignore[misc, valid-type]
        def __init__(self, **kwargs: object) -> None:
            super().__init__(transport=handler, **kwargs)  # type: ignore[arg-type]

    return Mocked


def test_redirect_not_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://evil.test/x"})

    monkeypatch.setattr(httpx, "Client", _client(httpx.MockTransport(handler)))
    with pytest.raises(ArtError, match="answered 302"):
        _download(f"{HOST}a.webp")
    assert seen == [f"{HOST}a.webp"]


def test_oversized_download_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b"x" * (hero_art.MAX_BYTES + 1)
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=body))
    monkeypatch.setattr(httpx, "Client", _client(transport))
    with pytest.raises(ArtError, match="larger than"):
        _download(f"{HOST}a.webp")


def test_download_returns_the_body(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, content=b"abc"))
    monkeypatch.setattr(httpx, "Client", _client(transport))
    assert _download(f"{HOST}a.webp") == b"abc"


def test_every_hero_gets_its_art(tmp_path: Path) -> None:
    cards_dir, version = _install(tmp_path)
    heroes = _heroes(cards_dir, version)
    assert heroes
    asked: list[str] = []

    def get(url: str) -> bytes:
        asked.append(url)
        return _card_image()

    report = _fetch_art(cards_dir, version, get)
    assert (report.saved, report.failed) == (len(heroes), ())
    assert list(report.heroes) == heroes
    files = sorted(path.name for path in (cards_dir / hero_art.ART_DIR).iterdir())
    assert files == sorted(hero_art.art_file_name(name) for name in heroes)
    assert len(asked) == len(heroes)


def test_existing_art_is_kept(tmp_path: Path) -> None:
    cards_dir, version = _install(tmp_path)
    heroes = _heroes(cards_dir, version)
    folder = cards_dir / hero_art.ART_DIR
    folder.mkdir()
    (folder / hero_art.art_file_name(heroes[0])).write_bytes(b"mine")

    report = _fetch_art(cards_dir, version, lambda _u: _card_image())
    assert report.saved == len(heroes) - 1
    assert (folder / hero_art.art_file_name(heroes[0])).read_bytes() == b"mine"
    again = _fetch_art(cards_dir, version, lambda _u: _card_image())
    assert (again.saved, again.failed) == (0, ())


def test_failed_download_is_not_fatal(tmp_path: Path) -> None:
    cards_dir, version = _install(tmp_path)
    heroes = _heroes(cards_dir, version)
    calls = 0

    def get(_url: str) -> bytes:
        nonlocal calls
        calls += 1
        if calls == 1:
            msg = "offline"
            raise ArtError(msg)
        return _card_image()

    report = _fetch_art(cards_dir, version, get)
    assert report.saved == len(heroes) - 1
    assert report.failed == ((heroes[0], "offline"),)


def test_a_host_that_does_not_answer_ends_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cards_dir, version = _install(tmp_path)
    heroes = _heroes(cards_dir, version)
    asked: list[str] = []
    clients: list[httpx.Client] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        msg = "timed out"
        raise httpx.ConnectTimeout(msg)

    real = hero_art.image_client
    monkeypatch.setattr(httpx, "Client", _client(httpx.MockTransport(handler)))
    monkeypatch.setattr(
        hero_art, "image_client", lambda: clients.append(real()) or clients[-1]
    )

    report = _fetch_art(cards_dir, version)

    assert len(asked) == hero_art.MAX_UNANSWERED < len(heroes)
    assert [name for name, _ in report.failed] == heroes[: hero_art.MAX_UNANSWERED]
    assert report.not_tried == len(heroes) - hero_art.MAX_UNANSWERED
    assert len(clients) == 1  # one for the whole run
    assert clients[0].is_closed
    text = cards_fetch.art_summary(report)
    assert f"{report.not_tried} more heroes were not tried" in text


def test_single_downloads_without_an_answer_do_not_end_the_run(tmp_path: Path) -> None:
    cards_dir, version = _install(tmp_path)
    heroes = _heroes(cards_dir, version)
    calls = 0

    def get(_url: str) -> bytes:
        nonlocal calls
        calls += 1
        if calls % hero_art.MAX_UNANSWERED:
            msg = "timed out"
            raise NoAnswerError(msg)
        return _card_image()

    report = _fetch_art(cards_dir, version, get)
    assert calls == len(heroes)
    assert report.not_tried == 0


def test_summary_lists_heroes_without_art() -> None:
    text = cards_fetch.art_summary(ArtReport(2, (("Kano", "offline"),)))
    assert text == "Hero art: 2 new\nHero art missing for 1 heroes:\n  Kano: offline\n"
    assert cards_fetch.art_summary(ArtReport(0, ())) == ""


def test_summary_lists_heroes_without_a_focal_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(hero_focus.HERO_FOCUS, "Dorinthea", (0.4, 0.3))
    heroes = tuple(f"Hero {n}" for n in range(8))
    text = cards_fetch.art_summary(ArtReport(0, (), ("Dorinthea", *heroes)))
    assert "8 heroes have no focal point yet" in text
    assert "Hero 4 and 3 more" in text
    assert "Dorinthea" not in text
    assert "hero_focus_review.py" in text


def test_main_prints_the_art_summary_and_still_succeeds(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cards_fetch, "fetch", lambda **_: _NOTHING)
    monkeypatch.setattr(
        cards_fetch,
        "fetch_hero_art",
        lambda *_a, **_k: ArtReport(0, (("Kano", "offline"),)),
    )
    assert cards_fetch.main(["--no-apply"]) == 0
    assert "Kano: offline" in capsys.readouterr().out


def test_main_updates_the_decks_before_the_art(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []
    not_applied = 3

    def apply(*_args: object) -> int:
        done.append("decks")
        return not_applied

    def art(*_args: object) -> ArtReport:
        done.append("art")
        return ArtReport(0, (("Kano", "offline"),), not_tried=7)

    monkeypatch.setattr(cards_fetch, "fetch", lambda **_: _NOTHING)
    monkeypatch.setattr(cards_fetch, "apply_to_library", apply)
    monkeypatch.setattr(cards_fetch, "fetch_hero_art", art)
    assert cards_fetch.main([]) == not_applied
    assert done == ["decks", "art"]
