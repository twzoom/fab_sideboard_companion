"""Tests for the "Hero nicknames" page's view."""

from fab_sideboard_companion.domain.hero_names import HeroNicknames
from fab_sideboard_companion.services.views.nickname_views import (
    NicknameRow,
    nicknames_view,
)

SLIPPY = "Arakni, 5L!p3d 7hRu 7h3 cR4X"
SLIPPY_ALIAS = "Arakni, 5L!p3d 7hRu 73h cR4X"
BRAVO = "Bravo, Star of the Show"
DORI = "Dorinthea Ironsong"
KANO = "Kano, Dracai of Aether"


def test_rows_sorted_and_marked_when_gone() -> None:
    nicknames = HeroNicknames({DORI: "Dori", BRAVO: "Showman"})

    view = nicknames_view(nicknames, [DORI, KANO])

    assert view.rows == (
        NicknameRow(BRAVO, "Showman", in_card_data=False),
        NicknameRow(DORI, "Dori", in_card_data=True),
    )


def test_options_skip_nicknamed_and_alias() -> None:
    nicknames = HeroNicknames({DORI: "Dori"})

    both = nicknames_view(nicknames, [KANO, SLIPPY_ALIAS, DORI, SLIPPY, BRAVO])
    assert both.options == (SLIPPY, BRAVO, KANO)

    alias_only = nicknames_view(nicknames, [SLIPPY_ALIAS, BRAVO])
    assert alias_only.options == (SLIPPY, BRAVO)

    named = nicknames_view(HeroNicknames({SLIPPY: "Slippy"}), [SLIPPY_ALIAS, BRAVO])
    assert named.rows == (NicknameRow(SLIPPY, "Slippy", in_card_data=True),)
    assert named.options == (BRAVO,)
