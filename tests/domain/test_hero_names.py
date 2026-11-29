"""Tests for hero short names, nicknames and labels."""

import datetime as dt
from collections.abc import MutableMapping
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_HERO_NICKNAMES,
    DEFAULT_NICKNAMES,
    MAX_NICKNAME_LENGTH,
    HeroNamer,
    HeroNicknames,
    NicknameError,
    canonical_hero,
    short_name,
)
from tests.factories import make_card

if TYPE_CHECKING:
    from fab_sideboard_companion.domain.cards import Card

TODAY = dt.date(2026, 11, 28)
LATER = dt.date(2027, 1, 1)

SLIPPY = "Arakni, 5L!p3d 7hRu 7h3 cR4X"
SLIPPY_ALIAS = "Arakni, 5L!p3d 7hRu 73h cR4X"

HEROES = (
    "Arakni, Huntsman",
    "Arakni, Marionette",
    SLIPPY,
    "Azalea, Ace in the Hole",
    "Bravo",
    "Bravo, Showstopper",
    "Kano",
)
NO_NICKNAMES = HeroNicknames({})


def hero(name: str, release_date: dt.date | None = dt.date(2020, 1, 1)) -> Card:
    return make_card(
        name, Pitch.WHITE, types=frozenset({"hero"}), release_date=release_date
    )


def namer(*heroes: Card, nicknames: HeroNicknames = NO_NICKNAMES) -> HeroNamer:
    return HeroNamer(heroes, nicknames, TODAY)


@pytest.mark.parametrize(
    ("full_name", "short"),
    [
        ("Dorinthea Ironsong", "Dorinthea"),
        ("Dash I/O", "Dash"),
        ("Kassai of the Golden Sand", "Kassai"),
        ("Zyggy Starlight", "Zyggy"),
        ("Valda Brightaxe", "Valda"),
        ("Jarl Vetreidi", "Jarl"),
        ("Maxx Nitro", "Maxx"),
        ("Victor Goldmane", "Victor"),
        ("Lyath Goldmane", "Lyath"),
        ("Gravy Bones", "Gravy"),
        ("Bravo, Showstopper", "Bravo"),
        ("Kano", "Kano"),
        ("Dr. Mortimer, Blight of the Pits", "Dr. Mortimer"),
        ("Data Doll MKII", "Data Doll MKII"),
        ("Dr. Mortimer", "Dr. Mortimer"),
        ("Professor Teklovossen", "Teklovossen"),
        ("Maxx 'The Hype' Nitro", "Maxx"),
    ],
)
def test_short_name(full_name: str, short: str) -> None:
    assert short_name(full_name) == short


def test_defaults() -> None:
    assert DEFAULT_HERO_NICKNAMES.by_hero == DEFAULT_NICKNAMES
    assert DEFAULT_HERO_NICKNAMES.nickname("Arakni, Marionette") == "Mario"
    assert DEFAULT_HERO_NICKNAMES.nickname("Arakni, Huntsman") == "Huntsman"
    assert DEFAULT_HERO_NICKNAMES.nickname(SLIPPY_ALIAS) == "Slippy"
    assert DEFAULT_HERO_NICKNAMES.nickname("Kano") is None


def test_by_hero_is_read_only_and_hashable() -> None:
    source = {"Kano": "Wizard", "Bravo": "Show"}
    nicknames = HeroNicknames(source)
    source["Kano"] = "Changed"
    assert not isinstance(nicknames.by_hero, MutableMapping)
    assert nicknames.nickname("Kano") == "Wizard"
    reordered = HeroNicknames({"Bravo": "Show", "Kano": "Wizard"})
    assert hash(nicknames) == hash(reordered)


def test_with_nickname_adds_and_replaces() -> None:
    added = NO_NICKNAMES.with_nickname("Kano", "  Wizard  ", HEROES)
    assert added.by_hero == {"Kano": "Wizard"}
    replaced = added.with_nickname("Kano", "wizard", HEROES)
    assert replaced.by_hero == {"Kano": "wizard"}
    assert added.by_hero == {"Kano": "Wizard"}
    assert NO_NICKNAMES.by_hero == {}


@pytest.mark.parametrize(
    ("target", "nickname"),
    [
        ("Kano", "Mario"),
        ("Kano", "mARIO"),
        ("Kano", "Bravo, Showstopper"),
        ("Kano", "bravo, showstopper"),
        ("Kano", "Azalea"),
        ("Kano", "AZALEA"),
        ("Bravo, Showstopper", "Bravo"),
        ("Arakni, Huntsman", "arakni"),
        # A nickname of a hero gone from the card data, and its names.
        ("Kano", "Old Timer"),
        ("Kano", "Gone, Long Ago"),
        ("Kano", "gone"),
    ],
)
def test_nickname_refused_when_taken(target: str, nickname: str) -> None:
    nicknames = HeroNicknames(
        {"Arakni, Marionette": "Mario", "Gone, Long Ago": "Old Timer"}
    )
    with pytest.raises(NicknameError, match=r"already|name"):
        nicknames.with_nickname(target, nickname, HEROES)


@pytest.mark.parametrize(
    ("target", "nickname"),
    [
        ("Azalea, Ace in the Hole", "Azalea"),
        ("Azalea, Ace in the Hole", "Azalea, Ace in the Hole"),
        ("Bravo, Showstopper", "bravo, showstopper"),
        ("Kano", "Kano"),
    ],
)
def test_own_names_allowed(target: str, nickname: str) -> None:
    changed = NO_NICKNAMES.with_nickname(target, nickname, HEROES)
    assert changed.nickname(target) == nickname


@pytest.mark.parametrize(
    "nickname", ["", "   ", "x" * (MAX_NICKNAME_LENGTH + 1), "Wiz\nard", "a\rb"]
)
def test_nickname_text_rules(nickname: str) -> None:
    with pytest.raises(NicknameError, match="nickname"):
        NO_NICKNAMES.with_nickname("Kano", nickname, HEROES)


def test_nickname_longest_allowed() -> None:
    longest = "x" * MAX_NICKNAME_LENGTH
    changed = NO_NICKNAMES.with_nickname("Kano", f" {longest}\n", HEROES)
    assert changed.nickname("Kano") == longest


def test_alias_counts_as_one_hero() -> None:
    changed = NO_NICKNAMES.with_nickname(SLIPPY_ALIAS, "Slips", HEROES)
    assert changed.by_hero == {SLIPPY: "Slips"}
    assert changed.nickname(SLIPPY) == "Slips"
    both = (*HEROES, SLIPPY_ALIAS)
    # The alias's full name belongs to the same hero, so it refuses nothing.
    own = changed.with_nickname(SLIPPY, SLIPPY_ALIAS, both)
    assert own.nickname(SLIPPY_ALIAS) == SLIPPY_ALIAS
    with pytest.raises(NicknameError):
        changed.with_nickname("Kano", SLIPPY_ALIAS, both)
    assert canonical_hero(SLIPPY_ALIAS) == SLIPPY
    assert canonical_hero("Kano") == "Kano"


def test_without() -> None:
    removed = DEFAULT_HERO_NICKNAMES.without(SLIPPY_ALIAS)
    assert removed.nickname(SLIPPY) is None
    assert removed.nickname("Arakni, Marionette") == "Mario"
    assert removed.without("Kano") == removed
    assert DEFAULT_HERO_NICKNAMES.nickname(SLIPPY) == "Slippy"


def test_json_round_trip() -> None:
    for nicknames in (NO_NICKNAMES, DEFAULT_HERO_NICKNAMES):
        assert HeroNicknames.from_json(nicknames.to_json()) == nicknames
    stored = f'{{"nicknames": {{"{SLIPPY_ALIAS}": " Slips "}}}}'
    assert HeroNicknames.from_json(stored).by_hero == {SLIPPY: "Slips"}


@pytest.mark.parametrize(
    "text",
    [
        "junk",
        "{}",
        '{"nicknames": []}',
        '{"nicknames": {"Kano": 1}}',
        '{"nicknames": {}, "extra": 1}',
        '{"nicknames": {"Kano": "  "}}',
        f'{{"nicknames": {{"Kano": "{"x" * (MAX_NICKNAME_LENGTH + 1)}"}}}}',
        f'{{"nicknames": {{"{SLIPPY}": "One", "{SLIPPY_ALIAS}": "Two"}}}}',
        '{"nicknames": {"Kano": "Wiz", "Bravo": "WIZ"}}',
    ],
)
def test_from_json_refuses(text: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        HeroNicknames.from_json(text)


def test_label_uses_nickname() -> None:
    nicknames = HeroNicknames({"Bravo, Showstopper": "Showie"})
    heroes = namer(
        hero("Bravo"), hero("Bravo, Showstopper"), hero("Kano"), nicknames=nicknames
    )
    assert heroes.label("Bravo, Showstopper") == "Showie"


def test_label_short_when_unique() -> None:
    heroes = namer(hero("Azalea, Ace in the Hole"), hero("Dorinthea Ironsong"))
    assert heroes.label("Azalea, Ace in the Hole") == "Azalea"
    assert heroes.label("Dorinthea Ironsong") == "Dorinthea"


def test_label_full_when_shared() -> None:
    heroes = namer(hero("Bravo"), hero("Bravo, Showstopper"))
    assert heroes.label("Bravo") == "Bravo"
    assert heroes.label("Bravo, Showstopper") == "Bravo, Showstopper"


@pytest.mark.parametrize("release_date", [LATER, None])
def test_unreleased_does_not_count_against_released(
    release_date: dt.date | None,
) -> None:
    heroes = namer(
        hero("Azalea, Ace in the Hole", TODAY), hero("Azalea, New", release_date)
    )
    assert heroes.label("Azalea, Ace in the Hole") == "Azalea"
    assert heroes.label("Azalea, New") == "Azalea, New"


def test_unreleased_counts_all() -> None:
    heroes = namer(
        hero("Azalea, New", LATER),
        hero("Azalea, Newer", None),
        hero("Nova, First", LATER),
    )
    assert heroes.label("Azalea, New") == "Azalea, New"
    assert heroes.label("Azalea, Newer") == "Azalea, Newer"
    assert heroes.label("Nova, First") == "Nova"


def test_short_name_taken_by_nickname() -> None:
    nicknames = HeroNicknames({"Kano": "azalea"})
    heroes = namer(hero("Azalea, Ace in the Hole"), nicknames=nicknames)
    assert heroes.label("Azalea, Ace in the Hole") == "Azalea, Ace in the Hole"


def test_unreleased_bare_name_may_equal_released_label() -> None:
    heroes = namer(hero("Kassai, Cintari Sellsword"), hero("Kassai", LATER))
    assert heroes.label("Kassai, Cintari Sellsword") == "Kassai"
    assert heroes.label("Kassai") == "Kassai"


def test_label_of_hero_not_in_list() -> None:
    nicknames = HeroNicknames({"Kano": "Wiz"})
    heroes = namer(hero("Azalea, New"), nicknames=nicknames)
    assert heroes.label("Azalea, Ace in the Hole") == "Azalea, Ace in the Hole"
    assert heroes.label("Kano") == "Wiz"


def test_alias_heroes_both_show_nickname() -> None:
    heroes = namer(hero(SLIPPY), hero(SLIPPY_ALIAS), nicknames=DEFAULT_HERO_NICKNAMES)
    assert heroes.label(SLIPPY) == "Slippy"
    assert heroes.label(SLIPPY_ALIAS) == "Slippy"
    # Without a nickname the two spellings don't make each other ambiguous.
    plain = namer(hero(SLIPPY), hero(SLIPPY_ALIAS))
    assert plain.label(SLIPPY) == "Arakni"
    assert plain.label(SLIPPY_ALIAS) == "Arakni"


def test_sort_key() -> None:
    nicknames = HeroNicknames({"Kano": "alpha"})
    heroes = namer(hero("Azalea, New"), hero("Kano"), nicknames=nicknames)
    assert heroes.sort_key("Kano") == ("alpha", "alpha")
    assert sorted(["Azalea, New", "Kano"], key=heroes.sort_key) == [
        "Kano",
        "Azalea, New",
    ]
