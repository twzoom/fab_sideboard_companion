"""Tests for the local legality override file."""

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards import overrides as overrides_module
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.cards.legality import CardFacts, LegalityData, decide
from fab_sideboard_companion.cards.overrides import (
    LegalityOverride,
    LegalityOverrides,
    OverrideError,
    load_default_overrides,
    load_overrides,
)
from fab_sideboard_companion.cards.policy import PolicyLists
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card

FIXTURES = Path(__file__).parents[1] / "fixtures"
SAMPLE_CARDS = FIXTURES / "cards_sample.csv"
SAMPLE_LEGALITY = FIXTURES / "legality_sample.json"

DASH = "Dash, Inventor Extraordinaire"
PITCHES = (Pitch.RED, Pitch.YELLOW, Pitch.BLUE)


def _write(tmp_path: Path, content: str | bytes) -> Path:
    path = tmp_path / "overrides.toml"
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return path


def _overrides(*entries: dict[str, object]) -> LegalityOverrides:
    return LegalityOverrides(
        source="my.toml",
        entries=tuple(LegalityOverride.model_validate(entry) for entry in entries),
    )


def _load(*entries: dict[str, object]) -> CardDatabase:
    return CardDatabase.from_path(
        SAMPLE_CARDS, SAMPLE_LEGALITY, overrides=_overrides(*entries)
    )


def _card(db: CardDatabase, name: str, pitch: Pitch = Pitch.WHITE) -> Card:
    return db.get(CardKey(name, pitch))


def _status(card: Card, fmt: Format) -> str:
    if not card.legality[fmt]:
        return "not legal"
    return "banned" if card.banned[fmt] else "legal"


def test_load_missing_file_is_empty(tmp_path: Path) -> None:
    assert load_overrides(tmp_path / "none.toml") == LegalityOverrides.empty()


@pytest.mark.parametrize("content", ["", "# nothing yet\n"])
def test_load_empty_file_is_empty(tmp_path: Path, content: str) -> None:
    path = _write(tmp_path, content)
    assert load_overrides(path) == LegalityOverrides(str(path), ())


def test_load_reads_entries(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
        [[card]]
        name = "Ball Lightning"
        cc = "legal"
        sage = "not legal"
        ll = "banned"

        [[card]]
        name = "Kano"
        living_legend = true
        """,
    )
    loaded = load_overrides(path)
    assert loaded.source == str(path)
    first, second = loaded.entries
    assert first.changes() == {"cc": "legal", "sage": "not legal", "ll": "banned"}
    assert first.pitch is None
    assert second.changes() == {"living_legend": True}


@pytest.mark.parametrize("pitch", ["red", "yellow", "blue", "purple"])
def test_load_reads_pitch(tmp_path: Path, pitch: str) -> None:
    text = f'[[card]]\nname = "X"\npitch = "{pitch}"\ncc = "banned"\n'
    (entry,) = load_overrides(_write(tmp_path, text)).entries
    assert entry.pitch == pitch


def test_load_accepts_bom(tmp_path: Path) -> None:
    text = '[[card]]\nname = "Olé"\ncc = "banned"\n'
    path = _write(tmp_path, text.encode("utf-8-sig"))
    assert load_overrides(path).entries[0].name == "Olé"


def _fails(path: Path, message: str) -> None:
    with pytest.raises(OverrideError, match=message) as info:
        load_overrides(path)
    assert str(path) in str(info.value)
    assert "fix or remove it" in str(info.value)


def test_load_rejects_bad_toml(tmp_path: Path) -> None:
    _fails(_write(tmp_path, "[[card]\n"), "can't be loaded")


def test_load_rejects_non_utf8(tmp_path: Path) -> None:
    text = '[[card]]\nname = "Olé"\ncc = "banned"\n'
    _fails(_write(tmp_path, text.encode("cp1252")), "utf-8")


def test_load_rejects_directory(tmp_path: Path) -> None:
    _fails(tmp_path, "can't be loaded")


@pytest.mark.parametrize(
    "content",
    [
        '[[card]]\nname = "X"\ncc = "legal"\nupf = "legal"\n',
        '[[cards]]\nname = "X"\ncc = "legal"\n',
    ],
)
def test_load_rejects_unknown_key(tmp_path: Path, content: str) -> None:
    _fails(_write(tmp_path, content), "Extra inputs are not permitted")


@pytest.mark.parametrize(
    "line",
    [
        'cc = "Legal"',
        'pitch = "green"',
        'living_legend = "true"',
        'll_restricted = "true"',
    ],
)
def test_load_rejects_bad_status(tmp_path: Path, line: str) -> None:
    content = f'[[card]]\nname = "X"\nsage = "legal"\n{line}\n'
    _fails(_write(tmp_path, content), line.split(maxsplit=1)[0])


def test_load_rejects_entry_without_change(tmp_path: Path) -> None:
    content = '[[card]]\nname = "X"\npitch = "red"\n'
    _fails(
        _write(tmp_path, content),
        "at least one of cc, sage, ll, ll_restricted, living_legend",
    )


def test_load_default_reads_patched_global(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert load_default_overrides() == LegalityOverrides.empty()
    path = _write(tmp_path, '[[card]]\nname = "X"\ncc = "banned"\n')
    monkeypatch.setattr(overrides_module, "DEFAULT_OVERRIDES_FILE", path)
    assert load_default_overrides().source == str(path)


def test_override_wins(card_db: CardDatabase) -> None:
    """An override beats each rule the build applies."""
    ball = ("Ball Lightning", Pitch.RED)
    sink = ("Sink Below", Pitch.RED)
    spring = ("Fabric of Spring", Pitch.YELLOW)
    # What the rules decide without overrides.
    assert _status(_card(card_db, *ball), Format.CC) == "banned"
    assert _status(_card(card_db, *sink), Format.CC) == "legal"
    assert _status(_card(card_db, "Anothos"), Format.CC) == "legal"
    assert _status(_card(card_db, "Kano"), Format.CC) == "not legal"  # young
    assert _status(_card(card_db, *spring), Format.SAGE) == "not legal"  # promo
    plating = _card(card_db, "Adaptive Plating")  # no SAGE rarity
    assert _status(plating, Format.SAGE) == "not legal"
    assert _status(_card(card_db, DASH), Format.CC) == "not legal"
    assert _card(card_db, DASH).living_legend

    db = _load(
        {"name": "Ball Lightning", "cc": "legal"},
        {"name": "Sink Below", "cc": "banned"},
        {"name": "Anothos", "cc": "not legal"},
        {"name": "Kano", "cc": "legal"},
        {"name": "Fabric of Spring", "sage": "legal"},
        {"name": "Adaptive Plating", "sage": "legal"},
        {"name": DASH, "cc": "legal", "living_legend": False},
    )
    assert _status(_card(db, *ball), Format.CC) == "legal"
    assert _status(_card(db, *sink), Format.CC) == "banned"
    assert _status(_card(db, "Anothos"), Format.CC) == "not legal"
    assert _status(_card(db, "Kano"), Format.CC) == "legal"
    assert _status(_card(db, *spring), Format.SAGE) == "legal"
    assert _status(_card(db, "Adaptive Plating"), Format.SAGE) == "legal"
    dash = _card(db, DASH)
    assert _status(dash, Format.CC) == "legal"
    assert not dash.living_legend


def test_override_living_legend_format(card_db: CardDatabase) -> None:
    assert _status(_card(card_db, "Kano"), Format.LL) == "not legal"  # young
    assert _status(_card(card_db, DASH), Format.LL) == "legal"
    db = _load(
        {"name": "Kano", "ll": "legal"},
        {"name": DASH, "ll": "banned"},
        {"name": "Anothos", "ll": "not legal"},
    )
    assert _status(_card(db, "Kano"), Format.LL) == "legal"
    assert _status(_card(db, "Anothos"), Format.LL) == "not legal"
    dash = _card(db, DASH)
    assert _status(dash, Format.LL) == "banned"
    built = _card(card_db, DASH)
    assert _status(dash, Format.CC) == _status(built, Format.CC)
    assert _status(dash, Format.SAGE) == _status(built, Format.SAGE)
    assert dash.living_legend == built.living_legend


def test_override_one_pitch() -> None:
    one = _load({"name": "Ball Lightning", "pitch": "yellow", "cc": "legal"})
    found = [_status(_card(one, "Ball Lightning", p), Format.CC) for p in PITCHES]
    assert found == ["banned", "legal", "banned"]
    every = _load({"name": "Ball Lightning", "cc": "not legal"})
    found = [_status(_card(every, "Ball Lightning", p), Format.CC) for p in PITCHES]
    assert found == ["not legal"] * 3


def test_override_no_cascade(card_db: CardDatabase) -> None:
    unretired = _load({"name": DASH, "cc": "legal", "living_legend": False})
    # Un-retiring Dash leaves her weapon not legal, as the page decided it.
    assert not _card(unretired, "Nebula Blade").legality[Format.CC]
    retired = _load({"name": "Kano", "cc": "not legal", "living_legend": True})
    assert _card(retired, "Kano").living_legend
    assert _card(retired, "Nebula Blade") == _card(card_db, "Nebula Blade")
    changed = _load({"name": DASH, "sage": "not legal", "living_legend": True})
    assert _card(changed, "Nebula Blade") == _card(card_db, "Nebula Blade")


def test_override_leaves_other_fields(card_db: CardDatabase) -> None:
    built = _card(card_db, DASH)
    dash = _card(_load({"name": DASH, "sage": "banned"}), DASH)
    assert _status(dash, Format.SAGE) == "banned"
    assert _status(dash, Format.CC) == _status(built, Format.CC)
    assert dash.living_legend == built.living_legend
    assert dash.release_date == built.release_date


def test_override_redundant_entry_is_fine(card_db: CardDatabase) -> None:
    db = _load(
        {"name": "Ball Lightning", "cc": "banned"},
        {"name": "Ball Lightning", "pitch": "red", "cc": "banned"},
        {"name": "Ball Lightning", "pitch": "red", "sage": "banned"},
    )
    key = CardKey("Ball Lightning", Pitch.RED)
    assert db.get(key) == card_db.get(key)


def test_override_ll_restricted(card_db: CardDatabase) -> None:
    blood = ("Blood on Her Hands", Pitch.YELLOW)
    assert _card(card_db, *blood).restricted[Format.LL]
    assert not _card(card_db, DASH).restricted[Format.LL]
    db = _load(
        {"name": "Blood on Her Hands", "ll_restricted": False},
        {"name": DASH, "ll_restricted": True},
    )
    assert not _card(db, *blood).restricted[Format.LL]
    assert _card(db, DASH).restricted[Format.LL]
    assert _card(db, DASH).legality == _card(card_db, DASH).legality
    # Another field leaves the mark as the page decided it.
    other = _load({"name": "Blood on Her Hands", "cc": "banned"})
    assert _card(other, *blood).restricted[Format.LL]


@pytest.mark.parametrize(
    "field", ["cc", "sage", "ll", "ll_restricted", "living_legend"]
)
def test_override_conflict_fails(field: str) -> None:
    flag = field in {"ll_restricted", "living_legend"}
    first, second = (True, False) if flag else ("legal", "banned")
    with pytest.raises(OverrideError, match=r"my\.toml, entries 1 and 3: ") as info:
        _load(
            {"name": DASH, field: first},
            {"name": "Kano", "cc": "legal"},
            {"name": DASH, field: second},
        )
    assert field in str(info.value)
    assert DASH in str(info.value)


def test_override_unknown_name_fails() -> None:
    with pytest.raises(OverrideError) as info:
        _load({"name": "Kano", "cc": "legal"}, {"name": "Nope", "cc": "legal"})
    assert str(info.value) == "my.toml, entry 2: 'Nope' matches no card"


@pytest.mark.parametrize("name", ["Nitro Mechanoid", "nitro mechanoid"])
def test_override_back_face_name_fails(name: str) -> None:
    with pytest.raises(OverrideError) as info:
        _load({"name": name, "cc": "legal"})
    assert str(info.value) == (
        f"my.toml, entry 1: {name!r} matches no card "
        "(back faces follow their front cards)"
    )


def _facts(card_id: str, name: str) -> CardFacts:
    return CardFacts(
        card_id=card_id,
        key=CardKey(name, Pitch.RED),
        hero=False,
        young=False,
        rarities=frozenset({"common"}),
        products=frozenset(),
    )


def _no_lists() -> LegalityData:
    nothing = PolicyLists(
        special_use_promos=(),
        living_legends=(),
        cc_banned=(),
        benched=(),
        sage_banned=(),
        ll_banned=(),
        ll_restricted=(),
    )
    return LegalityData(policy=nothing, release_dates={})


def test_override_wins_over_never_legal_rules() -> None:
    """The code's exceptions (#94) give way to the local override file."""
    hero = replace(
        _facts("h", "Fighter"),
        hero=True,
        types=frozenset({"hero", "pit-fighter"}),
    )
    facts = [hero, _facts("c", "Cut to Shreds")]
    overrides = _overrides(
        {"name": "Fighter", "cc": "legal"}, {"name": "Cut to Shreds", "cc": "legal"}
    )
    result = decide(facts, _no_lists(), overrides)
    for card_id in ("h", "c"):
        found = result[card_id]
        assert (found.cc, found.sage, found.ll) == ("legal", "not legal", "not legal")


def test_override_ambiguous_name_fails() -> None:
    data = _no_lists()
    facts = [_facts("a", "Cut n' Carve"), _facts("b", "Cut 'n Carve")]
    overrides = _overrides({"name": "cut n carve", "cc": "legal"})
    with pytest.raises(OverrideError, match=r"entry 1: .* matches several cards"):
        decide(facts, data, overrides)


def test_override_loose_name_matches() -> None:
    db = _load({"name": "ball  LIGHTNÍNG", "cc": "legal"})
    assert _status(_card(db, "Ball Lightning", Pitch.BLUE), Format.CC) == "legal"


def test_override_missing_pitch_fails() -> None:
    with pytest.raises(OverrideError) as info:
        _load({"name": "Ball Lightning", "pitch": "purple", "cc": "legal"})
    assert str(info.value) == "my.toml, entry 1: 'Ball Lightning' has no purple card"


def test_override_living_legend_non_hero_fails() -> None:
    with pytest.raises(OverrideError, match=r"entry 1: 'Anothos' is not a hero"):
        _load({"name": "Anothos", "living_legend": True})
    anothos = _card(_load({"name": "Anothos", "living_legend": False}), "Anothos")
    assert not anothos.living_legend


def test_override_back_face_follows_front(card_db: CardDatabase) -> None:
    back = CardKey("Nitro Mechanoid")
    assert card_db.get(back).legality[Format.CC]
    db = _load({"name": "Construct Nitro Mechanoid", "cc": "not legal"})
    assert not db.get(back).legality[Format.CC]
