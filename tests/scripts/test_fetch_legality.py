"""Tests for the card vault legality fetch script (no network: httpx.MockTransport)."""

import datetime as dt
import importlib.util
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import httpx
import pytest

from fab_sideboard_companion.cards.legality import (
    LegalityIndex,
    load_pinned_snapshot,
    parse_snapshot,
)
from fab_sideboard_companion.cards.schema import parse_raw_cards
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch

if TYPE_CHECKING:
    from collections.abc import Callable

    from fab_sideboard_companion.cards.legality import LegalitySnapshot

SCRIPT = Path(__file__).parents[2] / "scripts" / "fetch_legality.py"
_spec = importlib.util.spec_from_file_location("fetch_legality", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
fetch_legality = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_legality)

SAMPLE = Path(__file__).parents[1] / "fixtures" / "cards_sample.json"
TODAY = dt.date(2026, 11, 11)

CC = "Classic Constructed"
SAGE = "Silver Age"


def _row(card_id: str, name: str, pitch: int | None, typebox: str) -> dict[str, Any]:
    return {
        "card_id": card_id,
        "printed_name": name,
        "printed_pitch": pitch,
        "printed_typebox": typebox,
        "faces": [],
    }


ROWS = [
    _row("ball-lightning-1", "Ball Lightning", 1, "Lightning Action"),
    _row("comet-storm--shock-1", "Comet Storm||Shock", 1, "Wizard Action"),
    _row("dorinthea-ironsong", "Dorinthea Ironsong", None, "Warrior Hero"),
    _row("dash-inventor-extraordinaire", "Dash, Inventor Extraordinaire", None,
         "Mechanologist Hero"),
    _row("goldfin-harpoon", "Goldfin Harpoon", None, "Pirate Ranger Action - Arrow"),
    _row("kano", "Kano", None, "Wizard Hero - Young"),
    _row("chane", "Chane", None, "Shadow Runeblade Hero - Young"),
    _row("brand-new-card-1", "Brand New Card", 1, "Generic Action"),
]  # fmt: skip
LEGAL = {
    CC: {"comet-storm--shock-1", "dorinthea-ironsong", "goldfin-harpoon"},
    SAGE: {"goldfin-harpoon", "kano", "comet-storm--shock-1"},
}
PAGES = {
    "dash-inventor-extraordinaire": {
        CC: "banned",
        SAGE: "not legal",
        "Living Legend": "legal",
    },
    "chane": {CC: "not legal", SAGE: "banned", "Living Legend": "not legal"},
}
COMMUNITY_NAMES = {
    ("Ball Lightning", "1"),
    ("Comet Storm // Shock", "1"),
    ("Dorinthea Ironsong", ""),
    ("Dash, Inventor Extraordinaire", ""),
    ("Goldfin Harpoon", ""),
    ("Kano", ""),
    ("Chane", ""),
    ("Teklovossen, the Mechropotent", ""),  # back face: not in the vault
}


def _community() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(SAMPLE.read_text(encoding="utf-8"))
    return [card for card in data if (card["name"], card["pitch"]) in COMMUNITY_NAMES]


def _page(rows: list[dict[str, Any]], page: int, size: int) -> dict[str, Any]:
    chunk = rows[(page - 1) * size : page * size]
    more = page * size < len(rows)
    return {
        "count": len(rows),
        "next": f"{fetch_legality.BASE_URL}advanced-search/?page={page + 1}"
        if more
        else None,
        "previous": None,
        "results": chunk,
    }


class FakeVault:
    """Serves search pages (``page_size`` rows each) and card pages."""

    def __init__(self, page_size: int = 3) -> None:
        """Serve ``ROWS`` in pages of ``page_size``."""
        self.page_size = page_size
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        """Answer one request."""
        path = request.url.path.removeprefix("/carddb/api/v1/")
        self.paths.append(path)
        assert request.headers["User-Agent"] == fetch_legality.USER_AGENT
        params = request.url.params
        if path == "advanced-search/":
            assert params["language"] == "en"
            assert params["page_size"] == str(fetch_legality.PAGE_SIZE)
            fmt = params.get("legal_formats")
            rows = [row for row in ROWS if fmt is None or row["card_id"] in LEGAL[fmt]]
            return httpx.Response(
                200, json=_page(rows, int(params["page"]), self.page_size)
            )
        card_id = path.removeprefix("card_id/").removesuffix("/")
        legality = {
            name: {"legality": status, "reason": ""}
            for name, status in PAGES[card_id].items()
        }
        result = {"card_id": card_id, "card_legality": legality, "cores": []}
        return httpx.Response(200, json={"count": 1, "results": [result]})


class Client(Protocol):
    """The parts of the script's ``VaultClient`` the tests use."""

    requests: int

    def get(self, path: str) -> bytes:
        """GET a path."""
        ...

    def search(self, **params: str) -> list[object]:
        """Run a search."""
        ...

    def card_legality(self, card_id: str) -> dict[str, str]:
        """Read a card page."""
        ...


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    sleeps: list[float] | None = None,
) -> Client:
    record = sleeps if sleeps is not None else []
    return fetch_legality.VaultClient(
        transport=httpx.MockTransport(handler), sleep=record.append
    )


def _snapshot(vault: FakeVault | None = None) -> LegalitySnapshot:
    client = _client(vault or FakeVault())
    return fetch_legality.build_snapshot(
        client, parse_raw_cards(_community()), "v8.2.0", TODAY
    )


def test_build_snapshot_statuses() -> None:
    vault = FakeVault()
    snapshot = _snapshot(vault)
    by_id = {card.card_id: card for card in snapshot.cards}
    statuses = {card_id: (c.cc, c.sage) for card_id, c in by_id.items()}
    assert statuses == {
        # community: CC and SAGE banned; not in either legal list -> inferred
        "ball-lightning-1": ("banned", "banned"),
        "comet-storm--shock-1": ("legal", "legal"),
        # adult hero not legal in SAGE: not of SAGE age, so no card page
        "dorinthea-ironsong": ("legal", "not legal"),
        # adult hero missing from the CC list: read from its card page
        "dash-inventor-extraordinaire": ("banned", "not legal"),
        "goldfin-harpoon": ("legal", "legal"),
        # young hero: CC "not legal" without a card page
        "kano": ("not legal", "legal"),
        "chane": ("not legal", "banned"),
        # not in the community data: "not legal" where unlisted
        "brand-new-card-1": ("not legal", "not legal"),
    }
    assert by_id["dash-inventor-extraordinaire"].living_legend
    assert by_id["dash-inventor-extraordinaire"].checked
    assert by_id["chane"].checked
    assert not by_id["chane"].living_legend
    assert not by_id["kano"].checked
    # 3 pages of all cards, 1 + 1 pages of legal cards, 2 card pages
    assert snapshot.requests == len(vault.paths) == 7
    assert sorted(p for p in vault.paths if p.startswith("card_id/")) == [
        "card_id/chane/",
        "card_id/dash-inventor-extraordinaire/",
    ]
    assert (snapshot.fetched, snapshot.community_version) == ("2026-11-11", "v8.2.0")


def test_requests_are_spaced_out() -> None:
    sleeps: list[float] = []
    client = _client(FakeVault(), sleeps)
    client.search(language="en")
    assert sleeps == [fetch_legality.DELAY] * 2  # 3 pages, no wait before the first


def test_retries_server_errors_with_backoff() -> None:
    answers = iter([503, 429, 200])
    sleeps: list[float] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(answers), json={})

    client = _client(handler, sleeps)
    assert client.get("x/") == b"{}"
    assert client.requests == 3
    delay = fetch_legality.DELAY
    assert sleeps == [delay * 2, delay * 4]


def test_gives_up_after_retries() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        msg = "offline"
        raise httpx.ConnectError(msg, request=request)

    client = _client(handler)
    with pytest.raises(fetch_legality.FetchError, match="offline"):
        client.get("x/")
    assert client.requests == fetch_legality.RETRIES


def test_client_error_is_not_retried() -> None:
    client = _client(lambda _request: httpx.Response(404))
    with pytest.raises(fetch_legality.FetchError, match="HTTP 404"):
        client.get("card_id/nope/")
    assert client.requests == 1


def test_unexpected_shape_fails_loudly() -> None:
    client = _client(lambda _request: httpx.Response(200, json={"results": "x"}))
    with pytest.raises(fetch_legality.FetchError, match="unexpected response"):
        client.search(language="en")


def test_incomplete_search_fails() -> None:
    page = {"count": 5, "next": None, "results": [ROWS[0]]}
    client = _client(lambda _request: httpx.Response(200, json=page))
    with pytest.raises(fetch_legality.FetchError, match="got 1 of 5"):
        client.search(language="en")


def test_endless_search_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch_legality, "MAX_PAGES", 2)
    page = {"count": 9, "next": "more", "results": [ROWS[0]]}
    client = _client(lambda _request: httpx.Response(200, json=page))
    with pytest.raises(fetch_legality.FetchError, match="more than 2 pages"):
        client.search(language="en")


def test_card_page_must_be_the_card() -> None:
    page = {"count": 0, "results": []}
    client = _client(lambda _request: httpx.Response(200, json=page))
    with pytest.raises(fetch_legality.FetchError, match="exactly that card"):
        client.card_legality("kano")


def test_serialize_round_trips_one_card_per_line() -> None:
    snapshot = _snapshot()
    content = fetch_legality.serialize(snapshot)
    assert parse_snapshot(content) == snapshot
    lines = content.decode().splitlines()
    assert sum(line.lstrip().startswith('{"card_id"') for line in lines) == len(
        snapshot.cards
    )


def test_report_lists_renames_missing_cards_and_diffs() -> None:
    raws = parse_raw_cards(_community())
    lines, usable = fetch_legality.report(raws, _snapshot())
    assert usable
    text = "\n".join(lines)
    assert "'Comet Storm||Shock' (1) = 'Comet Storm // Shock'" in text
    assert "Teklovossen, the Mechropotent (back face)" in text
    assert "1 vault cards not in the community data" in text
    assert "hero Kano: banned -> legal" in text
    assert "hero Chane: legal -> banned" in text
    assert "hero Dash, Inventor Extraordinaire" not in text  # LL either way


def test_report_blocks_missing_decklist_cards() -> None:
    raws = parse_raw_cards(_community())
    snapshot = _snapshot()
    without = snapshot.model_copy(
        update={"cards": [c for c in snapshot.cards if c.name != "Goldfin Harpoon"]}
    )
    lines, usable = fetch_legality.report(raws, without)
    assert not usable
    assert lines[-1] == "  Goldfin Harpoon"


def _cards_dir(tmp_path: Path) -> Path:
    (tmp_path / "VERSION").write_text("v0\n", encoding="utf-8")
    (tmp_path / "v0").mkdir()
    (tmp_path / "v0" / "card.json").write_text(json.dumps(_community()))
    return tmp_path


def test_fetch_writes_and_pins_snapshot(tmp_path: Path) -> None:
    cards_dir = _cards_dir(tmp_path)
    target, lines = fetch_legality.fetch(cards_dir, _client(FakeVault()), TODAY)
    assert target == cards_dir / "legality" / "vault-2026-11-11.json"
    assert lines[0] == "7 requests, 8 vault cards"
    snapshot = load_pinned_snapshot(cards_dir)
    kano = LegalityIndex(snapshot.cards).get(CardKey("Kano"))
    assert kano is not None
    assert kano.sage == "legal"
    comet = LegalityIndex(snapshot.cards).get(
        CardKey("Comet Storm // Shock", Pitch.RED)
    )
    assert comet is not None


def test_fetch_needs_community_data(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("v0\n", encoding="utf-8")
    with pytest.raises(fetch_legality.FetchError, match="fetch_cards"):
        fetch_legality.fetch(tmp_path, _client(FakeVault()), TODAY)


def test_fetch_refuses_unusable_snapshot(tmp_path: Path) -> None:
    cards_dir = _cards_dir(tmp_path)
    removed = [row for row in ROWS if row["card_id"] != "goldfin-harpoon"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("advanced-search/"):
            params = request.url.params
            fmt = params.get("legal_formats")
            rows = [r for r in removed if fmt is None or r["card_id"] in LEGAL[fmt]]
            return httpx.Response(200, json=_page(rows, int(params["page"]), 100))
        return FakeVault()(request)

    with pytest.raises(fetch_legality.FetchError, match="missing from the vault"):
        fetch_legality.fetch(cards_dir, _client(handler), TODAY)
    assert not (cards_dir / "legality").exists()


def test_fetch_reports_conflicting_duplicates(tmp_path: Path) -> None:
    cards_dir = _cards_dir(tmp_path)
    twin = _row("ball-lightning-1b", "Ball  Lightning", 1, "Lightning Action")
    legal_cc = {*LEGAL[CC], "ball-lightning-1b"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("advanced-search/"):
            params = request.url.params
            fmt = params.get("legal_formats")
            legal = legal_cc if fmt == CC else LEGAL.get(fmt or "", set())
            rows = [r for r in [*ROWS, twin] if fmt is None or r["card_id"] in legal]
            return httpx.Response(200, json=_page(rows, int(params["page"]), 100))
        return FakeVault()(request)

    with pytest.raises(fetch_legality.FetchError, match="differ in legality"):
        fetch_legality.fetch(cards_dir, _client(handler), TODAY)


def test_main_reports_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> tuple[Path, list[str]]:
        msg = "boom"
        raise fetch_legality.FetchError(msg)

    monkeypatch.setattr(fetch_legality, "fetch", fail)
    assert fetch_legality.main() == 1
    assert "fetch_legality: boom" in capsys.readouterr().err


def test_main_prints_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "vault.json"
    monkeypatch.setattr(fetch_legality, "fetch", lambda: (target, ["7 requests"]))
    assert fetch_legality.main() == 0
    assert capsys.readouterr().out == f"7 requests\nwrote {target}\n"


def test_user_agent_is_a_plain_client_name() -> None:
    """The fetch identifies itself honestly and never imitates a browser."""
    agent = fetch_legality.USER_AGENT
    assert agent == "fab-sideboard-companion (legality snapshot fetch)"
    assert not any(
        word in agent for word in ("Mozilla", "Chrome", "Safari", "AppleWebKit")
    )
