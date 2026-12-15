"""Tests for the "Hero aliases" page's view."""

from fab_sideboard_companion.domain.hero_names import HeroAliases
from fab_sideboard_companion.services.views.alias_views import (
    AliasRow,
    aliases_view,
)

SLIPPY = "Arakni, 5L!p3d 7hRu 7h3 cR4X"
SLIPPY_ALIAS = "Arakni, 5L!p3d 7hRu 73h cR4X"
BRAVO = "Bravo, Star of the Show"
DORI = "Dorinthea Ironsong"
KANO = "Kano, Dracai of Aether"


def test_rows_sorted_and_marked_when_gone() -> None:
    aliases = HeroAliases({DORI: ("Dori", "Dor"), BRAVO: ("Showman",)}, {DORI: "Dor"})

    view = aliases_view(aliases, [DORI, KANO])

    assert view.rows == (
        AliasRow(BRAVO, ("Showman",), None, in_card_data=False),
        AliasRow(DORI, ("Dori", "Dor"), "Dor", in_card_data=True),
    )


def test_options_list_every_hero_by_canonical_name() -> None:
    aliases = HeroAliases.selecting({DORI: "Dori"})

    both = aliases_view(aliases, [KANO, SLIPPY_ALIAS, DORI, SLIPPY, BRAVO])
    assert both.options == (SLIPPY, BRAVO, DORI, KANO)

    alias_only = aliases_view(aliases, [SLIPPY_ALIAS, BRAVO])
    assert alias_only.options == (SLIPPY, BRAVO)

    named = aliases_view(HeroAliases.selecting({SLIPPY: "Slippy"}), [SLIPPY_ALIAS])
    assert named.rows == (AliasRow(SLIPPY, ("Slippy",), "Slippy", in_card_data=True),)
