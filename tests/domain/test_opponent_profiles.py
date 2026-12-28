"""Tests for the opponent profile file and its loader."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.domain.opponent_profiles import (
    Archetype,
    Behavior,
    HeroProfile,
    OpponentProfileError,
    Pace,
    load_opponent_profiles,
)
from fab_sideboard_companion.engine.tags import inferred_tags

if TYPE_CHECKING:
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase

_HEADER = 'schema_version = 1\nreviewed = "2026-01-01"\n'
_STYLE = '[[hero.style]]\nname = "Main"\narchetype = "aggro"\npace = "fast"\n'
_HERO = '[[hero]]\nname = "Some Hero"\nformat = "CC"\narchetypes = ["aggro"]\n'


def _file(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "profiles.toml"
    path.write_text(content, encoding="utf-8")
    return path


def test_a_full_entry_loads(tmp_path: Path) -> None:
    content = (
        _HEADER
        + _HERO
        + 'mechanics = ["kw:go-again"]\nweak_to = ["kw:dominate"]\n'
        + 'ignores = ["type:item"]\nstruggles_against = ["kw:intimidate"]\n'
        + 'punishable = ["draws-two"]\n'
        + _STYLE
        + _STYLE.replace("Main", "Other").replace("fast", "slow")
    )
    profiles = load_opponent_profiles(_file(tmp_path, content))
    profile = profiles.profile(Format.CC, "Some Hero")
    assert profiles.reviewed == "2026-01-01"
    assert profile.archetypes == (Archetype.AGGRO,)
    assert [(s.name, s.pace) for s in profile.styles] == [
        ("Main", Pace.FAST),
        ("Other", Pace.SLOW),
    ]
    assert profile.mechanics == ("kw:go-again",)
    assert profile.weak_to == ("kw:dominate",)
    assert profile.ignores == ("type:item",)
    assert profile.struggles_against == ("kw:intimidate",)
    assert profile.punishable == (Behavior.DRAWS_TWO,)


def test_a_hero_without_an_entry_has_an_empty_profile(tmp_path: Path) -> None:
    profiles = load_opponent_profiles(_file(tmp_path, _HEADER + _HERO + _STYLE))
    assert profiles.profile(Format.CC, "Nobody") == HeroProfile()
    assert profiles.profile(Format.SAGE, "Some Hero") == HeroProfile()


def test_one_hero_may_be_listed_in_two_formats(tmp_path: Path) -> None:
    entry = _HERO + _STYLE
    content = _HEADER + entry + entry.replace('"CC"', '"SAGE"')
    assert len(load_opponent_profiles(_file(tmp_path, content)).heroes) == 2


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (_HERO + "extra = 1\n" + _STYLE, "extra"),
        (_HERO + _STYLE + "extra = 1\n", "extra"),
        (_HERO.replace('["aggro"]', '["combo"]') + _STYLE, "combo"),
        (_HERO + _STYLE.replace('"aggro"', '"combo"'), "combo"),
        (_HERO.replace('["aggro"]', "[]") + _STYLE, "archetypes"),
        (
            _HERO.replace('["aggro"]', '["aggro", "control", "arcane"]') + _STYLE,
            "at most 2",
        ),
        (_HERO.replace('["aggro"]', '["aggro", "aggro"]') + _STYLE, "listed twice"),
        ((_HERO + _STYLE) * 2, "listed twice: CC Some Hero"),
        (_HERO, "style"),
        (
            _HERO + _STYLE + _HERO.replace("Some", "Next") + _STYLE * 2,
            r"hero 'Next Hero' \(CC\): .*listed twice: Main",
        ),
        (
            _HERO + _STYLE + _HERO.replace("Some Hero", "Some Hero ") + _STYLE,
            "listed twice: CC Some Hero",
        ),
        (_HERO.replace("Some Hero", " ") + _STYLE, "at least 1 character"),
        (_HERO + 'mechanics = ["kw:Go-Again"]\n' + _STYLE, "not a card tag"),
        (_HERO + _STYLE * 2, "listed twice: Main"),
        (_HERO + 'mechanics = ["go-again"]\n' + _STYLE, "not a card tag"),
        (_HERO + 'mechanics = ["kw:go again"]\n' + _STYLE, "not a card tag"),
        (_HERO + 'punishable = ["naps"]\n' + _STYLE, "naps"),
        (
            _HERO + 'weak_to = ["kw:ward"]\nignores = ["kw:ward"]\n' + _STYLE,
            "both in weak_to and ignores",
        ),
        (_HERO.replace('"CC"', '"Blitz"') + _STYLE, "Blitz"),
        ("[[hero]\n", "can't be loaded"),
    ],
)
def test_a_bad_file_is_refused(tmp_path: Path, content: str, message: str) -> None:
    with pytest.raises(OpponentProfileError, match=message):
        load_opponent_profiles(_file(tmp_path, _HEADER + content))


def test_another_schema_version_is_refused(tmp_path: Path) -> None:
    content = _HEADER.replace("= 1", "= 2")
    with pytest.raises(OpponentProfileError, match="schema_version"):
        load_opponent_profiles(_file(tmp_path, content))


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(OpponentProfileError, match="can't be loaded"):
        load_opponent_profiles(tmp_path / "none.toml")


def test_the_shipped_file_loads() -> None:
    assert load_opponent_profiles().heroes


@pytest.mark.slow
def test_the_shipped_file_fits_the_card_data(pinned_card_db: CardDatabase) -> None:
    """Every hero is legal in its format; every tag is on some card."""
    heroes = {fmt: {c.key.name for c in pinned_card_db.heroes(fmt)} for fmt in Format}
    tags = {tag for card in pinned_card_db for tag in inferred_tags(card)}
    for (fmt, name), profile in load_opponent_profiles().heroes.items():
        assert name in heroes[fmt], f"{name} is not a legal {fmt} hero"
        named = (
            *profile.mechanics,
            *profile.weak_to,
            *profile.ignores,
            *profile.struggles_against,
        )
        assert set(named) <= tags, f"{name}: no card has {sorted(set(named) - tags)}"
