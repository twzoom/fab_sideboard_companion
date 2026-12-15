"""Tests for hero short names, aliases and labels."""

import datetime as dt
from collections.abc import MutableMapping
from typing import TYPE_CHECKING, Any

import pytest

from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.hero_names import (
    DEFAULT_ALIASES,
    DEFAULT_HERO_ALIASES,
    MAX_ALIAS_LENGTH,
    AliasError,
    HeroAliases,
    HeroNamer,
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
NO_ALIASES = HeroAliases({})


def hero(name: str, release_date: dt.date | None = dt.date(2020, 1, 1)) -> Card:
    return make_card(
        name, Pitch.WHITE, types=frozenset({"hero"}), release_date=release_date
    )


def namer(*heroes: Card, aliases: HeroAliases = NO_ALIASES) -> HeroNamer:
    return HeroNamer(heroes, aliases, TODAY)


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
    assert DEFAULT_HERO_ALIASES.selected == DEFAULT_ALIASES
    assert DEFAULT_HERO_ALIASES.aliases("Arakni, Marionette") == ("Mario",)
    assert DEFAULT_HERO_ALIASES.selected_alias("Arakni, Huntsman") == "Huntsman"
    assert DEFAULT_HERO_ALIASES.selected_alias(SLIPPY_ALIAS) == "Slippy"
    assert DEFAULT_HERO_ALIASES.selected_alias("Kano") is None


def test_maps_are_read_only_and_hashable() -> None:
    source = {"Kano": ("Wizard",), "Bravo": ("Show",)}
    aliases = HeroAliases(source, {"Kano": "Wizard"})
    source["Kano"] = ("Changed",)
    assert not isinstance(aliases.by_hero, MutableMapping)
    assert not isinstance(aliases.selected, MutableMapping)
    assert aliases.aliases("Kano") == ("Wizard",)
    reordered = HeroAliases(
        {"Bravo": ("Show",), "Kano": ("Wizard",)}, {"Kano": "Wizard"}
    )
    assert hash(aliases) == hash(reordered)


def test_a_text_instead_of_a_list_is_a_type_error() -> None:
    wrong: Any = {"Kano": "Wizard"}
    with pytest.raises(TypeError, match="list"):
        HeroAliases(wrong)


def test_with_alias_adds_many_and_keeps_the_first() -> None:
    added = NO_ALIASES.with_alias("Kano", "  Wizard  ", HEROES)
    more = added.with_alias("Kano", "Kano the Wise", HEROES)
    assert more.aliases("Kano") == ("Wizard", "Kano the Wise")
    assert more.selected == {}
    # An alias the hero has (loosely) is left as it is.
    assert more.with_alias("Kano", "wizard", HEROES) == more
    assert added.aliases("Kano") == ("Wizard",)
    assert NO_ALIASES.by_hero == {}


def test_selection() -> None:
    aliases = (
        NO_ALIASES.with_alias("Kano", "Wizard", HEROES)
        .with_alias("Kano", "Wiz", HEROES)
        .with_selected("Kano", "Wizard")
    )
    assert aliases.selected_alias("Kano") == "Wizard"
    other = aliases.with_selected("Kano", "wiz")
    assert other.selected == {"Kano": "Wiz"}
    assert other.with_selected("Kano", None).selected == {}
    with pytest.raises(AliasError, match="not an alias"):
        aliases.with_selected("Kano", "Nope")
    with pytest.raises(AliasError, match="not an alias"):
        aliases.with_selected("Bravo", "Wizard")


def test_selection_must_be_one_of_the_aliases() -> None:
    with pytest.raises(AliasError, match="not an alias"):
        HeroAliases({"Kano": ("Wiz",)}, {"Kano": "Other"})
    with pytest.raises(AliasError, match="not an alias"):
        HeroAliases({"Kano": ("Wiz",)}, {"Bravo": "Wiz"})
    with pytest.raises(AliasError, match="no aliases"):
        HeroAliases({"Kano": ()})


@pytest.mark.parametrize(
    ("target", "alias"),
    [
        ("Kano", "Mario"),
        ("Kano", "mARIO"),
        ("Kano", "Bravo, Showstopper"),
        ("Kano", "bravo, showstopper"),
        ("Kano", "Azalea"),
        ("Kano", "AZALEA"),
        ("Bravo, Showstopper", "Bravo"),
        ("Arakni, Huntsman", "arakni"),
        # An alias of a hero gone from the card data, and its names.
        ("Kano", "Old Timer"),
        ("Kano", "Gone, Long Ago"),
        ("Kano", "gone"),
        # A second alias of the other hero counts too (not only the selected).
        ("Kano", "Marionette"),
    ],
)
def test_alias_refused_when_taken(target: str, alias: str) -> None:
    aliases = HeroAliases(
        {
            "Arakni, Marionette": ("Mario", "Marionette"),
            "Gone, Long Ago": ("Old Timer",),
        },
        {"Arakni, Marionette": "Mario"},
    )
    with pytest.raises(AliasError, match=r"already|name"):
        aliases.with_alias(target, alias, HEROES)


@pytest.mark.parametrize("text", ["mirror", "Mirror", " MIRROR "])
def test_mirror_is_built_in_and_never_stored(text: str) -> None:
    with pytest.raises(AliasError, match="built in"):
        NO_ALIASES.with_alias("Kano", text, HEROES)
    with pytest.raises(AliasError, match="built in"):
        HeroAliases({"Kano": (text,)})
    assert "mirror" not in DEFAULT_HERO_ALIASES.to_json().casefold()


def test_loosely_equal_aliases_of_two_heroes_are_refused() -> None:
    aliases = NO_ALIASES.with_alias("Kano", "Jo-Jo", HEROES)
    with pytest.raises(AliasError, match="already"):
        aliases.with_alias("Bravo", "jo jo", HEROES)
    with pytest.raises(AliasError, match="alias of"):
        HeroAliases({"Kano": ("Jo-Jo",), "Bravo": ("jo jo",)})


@pytest.mark.parametrize(
    ("target", "alias"),
    [
        ("Azalea, Ace in the Hole", "Azalea"),
        ("Azalea, Ace in the Hole", "Azalea, Ace in the Hole"),
        ("Bravo, Showstopper", "bravo, showstopper"),
        ("Kano", "Kano"),
    ],
)
def test_own_names_allowed(target: str, alias: str) -> None:
    changed = NO_ALIASES.with_alias(target, alias, HEROES)
    assert changed.aliases(target) == (alias,)


@pytest.mark.parametrize(
    "alias", ["", "   ", "x" * (MAX_ALIAS_LENGTH + 1), "Wiz\nard", "a\rb"]
)
def test_alias_text_rules(alias: str) -> None:
    with pytest.raises(AliasError, match="alias"):
        NO_ALIASES.with_alias("Kano", alias, HEROES)


def test_alias_longest_allowed() -> None:
    longest = "x" * MAX_ALIAS_LENGTH
    changed = NO_ALIASES.with_alias("Kano", f" {longest}\n", HEROES)
    assert changed.aliases("Kano") == (longest,)


def test_spelling_counts_as_one_hero() -> None:
    changed = NO_ALIASES.with_alias(SLIPPY_ALIAS, "Slips", HEROES)
    assert changed.by_hero == {SLIPPY: ("Slips",)}
    assert changed.aliases(SLIPPY) == ("Slips",)
    both = (*HEROES, SLIPPY_ALIAS)
    # The other spelling's full name belongs to the same hero: it refuses nothing.
    own = changed.with_alias(SLIPPY, SLIPPY_ALIAS, both)
    assert SLIPPY_ALIAS in own.aliases(SLIPPY)
    with pytest.raises(AliasError):
        changed.with_alias("Kano", SLIPPY_ALIAS, both)
    assert canonical_hero(SLIPPY_ALIAS) == SLIPPY
    assert canonical_hero("Kano") == "Kano"


def test_without_alias() -> None:
    removed = DEFAULT_HERO_ALIASES.without_alias(SLIPPY_ALIAS, "slippy")
    # The last alias drops the hero; the selection goes with it.
    assert SLIPPY not in removed.by_hero
    assert removed.selected_alias(SLIPPY) is None
    assert removed.selected_alias("Arakni, Marionette") == "Mario"
    assert removed.without_alias("Kano", "x") == removed
    assert DEFAULT_HERO_ALIASES.selected_alias(SLIPPY) == "Slippy"


def test_removing_the_selected_alias_unselects_it() -> None:
    aliases = HeroAliases({"Kano": ("Wiz", "Wizard")}, {"Kano": "Wiz"})
    assert aliases.without_alias("Kano", "Wiz").selected == {}
    assert aliases.without_alias("Kano", "Wiz").aliases("Kano") == ("Wizard",)
    assert aliases.without_alias("Kano", "Wizard").selected == {"Kano": "Wiz"}


def test_json_round_trip() -> None:
    many = HeroAliases({"Kano": ("Wiz", "Wizard")}, {"Kano": "Wizard"})
    for aliases in (NO_ALIASES, DEFAULT_HERO_ALIASES, many):
        assert HeroAliases.from_json(aliases.to_json()) == aliases
    stored = f'{{"aliases": {{"{SLIPPY_ALIAS}": [" Slips "]}}, "selected": {{}}}}'
    assert HeroAliases.from_json(stored).by_hero == {SLIPPY: ("Slips",)}


@pytest.mark.parametrize(
    "text",
    [
        "junk",
        "{}",
        '{"aliases": {}}',
        '{"aliases": [], "selected": {}}',
        '{"aliases": {"Kano": "Wiz"}, "selected": {}}',
        '{"aliases": {"Kano": [1]}, "selected": {}}',
        '{"aliases": {}, "selected": {}, "extra": 1}',
        '{"aliases": {"Kano": ["  "]}, "selected": {}}',
        '{"aliases": {"Kano": []}, "selected": {}}',
        '{"aliases": {"Kano": ["Wiz"]}, "selected": {"Kano": "Other"}}',
        '{"aliases": {"Kano": ["Wiz", "wiz"]}, "selected": {}}',
        '{"aliases": {"Kano": ["Wiz"], "Bravo": ["WIZ"]}, "selected": {}}',
        '{"aliases": {"Kano": ["Mirror"]}, "selected": {}}',
        f'{{"aliases": {{"Kano": ["{"x" * (MAX_ALIAS_LENGTH + 1)}"]}}, "selected": {{}}}}',
        f'{{"aliases": {{"{SLIPPY}": ["One"], "{SLIPPY_ALIAS}": ["Two"]}}, "selected": {{}}}}',
    ],
)
def test_from_json_refuses(text: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        HeroAliases.from_json(text)


def test_label_uses_the_selected_alias() -> None:
    aliases = HeroAliases(
        {"Bravo, Showstopper": ("Showie", "Bravo S")}, {"Bravo, Showstopper": "Showie"}
    )
    heroes = namer(
        hero("Bravo"), hero("Bravo, Showstopper"), hero("Kano"), aliases=aliases
    )
    assert heroes.label("Bravo, Showstopper") == "Showie"


def test_label_ignores_aliases_that_are_not_selected() -> None:
    aliases = HeroAliases({"Bravo, Showstopper": ("Showie",)})
    heroes = namer(hero("Bravo, Showstopper"), hero("Kano"), aliases=aliases)
    assert heroes.label("Bravo, Showstopper") == "Bravo"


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


def test_short_name_taken_by_a_selected_alias() -> None:
    aliases = HeroAliases.selecting({"Kano": "azalea"})
    heroes = namer(hero("Azalea, Ace in the Hole"), aliases=aliases)
    assert heroes.label("Azalea, Ace in the Hole") == "Azalea, Ace in the Hole"


def test_short_name_not_taken_by_an_alias_that_is_not_selected() -> None:
    aliases = HeroAliases({"Kano": ("azalea",)})
    heroes = namer(hero("Azalea, Ace in the Hole"), aliases=aliases)
    assert heroes.label("Azalea, Ace in the Hole") == "Azalea"


def test_unreleased_bare_name_may_equal_released_label() -> None:
    heroes = namer(hero("Kassai, Cintari Sellsword"), hero("Kassai", LATER))
    assert heroes.label("Kassai, Cintari Sellsword") == "Kassai"
    assert heroes.label("Kassai") == "Kassai"


def test_label_of_hero_not_in_list() -> None:
    aliases = HeroAliases.selecting({"Kano": "Wiz"})
    heroes = namer(hero("Azalea, New"), aliases=aliases)
    assert heroes.label("Azalea, Ace in the Hole") == "Azalea, Ace in the Hole"
    assert heroes.label("Kano") == "Wiz"


def test_both_spellings_show_the_alias() -> None:
    heroes = namer(hero(SLIPPY), hero(SLIPPY_ALIAS), aliases=DEFAULT_HERO_ALIASES)
    assert heroes.label(SLIPPY) == "Slippy"
    assert heroes.label(SLIPPY_ALIAS) == "Slippy"
    # Without an alias the two spellings don't make each other ambiguous.
    plain = namer(hero(SLIPPY), hero(SLIPPY_ALIAS))
    assert plain.label(SLIPPY) == "Arakni"
    assert plain.label(SLIPPY_ALIAS) == "Arakni"


def test_sort_key() -> None:
    aliases = HeroAliases.selecting({"Kano": "alpha"})
    heroes = namer(hero("Azalea, New"), hero("Kano"), aliases=aliases)
    assert heroes.sort_key("Kano") == ("alpha", "alpha")
    assert sorted(["Azalea, New", "Kano"], key=heroes.sort_key) == [
        "Kano",
        "Azalea, New",
    ]
