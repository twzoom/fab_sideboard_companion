"""``AppTest`` tests of new sideboard card suggestions."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.rules import Side
from fab_sideboard_companion.ui import state
from tests.factories import SIDE_FILLERS
from tests.ui.app_helpers import (
    BRAVO_NAME,
    DORI_NAME,
    click,
    click_key,
    new_card_deck,
    new_card_keys,
    open_deck,
    open_page,
    pk,
)

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase


# --- New sideboard card suggestions --------------------------------------------------


def suggested_heroes(deck_id: int) -> list[str]:
    found = services.new_card_suggestions(deck_id)
    return sorted(m.plan.hero.name for card in found for m in card.matchups)


def test_new_card_box_and_dismiss(clean_app: None, clean_db: CardDatabase) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    app = open_deck(deck_id)
    assert "**New sideboard cards (1)**" in [m.value for m in app.markdown]
    assert f"nc_add_{new}_{BRAVO_NAME}" in new_card_keys(app)
    app = click_key(app, f"nc_dismiss_{new}")
    assert new_card_keys(app) == set()
    assert suggested_heroes(deck_id) == []


def test_new_card_flag_dismisses_one_matchup(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    app = open_page(deck_id)
    assert any("New sideboard card" in i.value for i in app.info)
    app = click_key(app, f"mu_nc_dismiss_{new}")
    assert not any("New sideboard card" in i.value for i in app.info)
    assert suggested_heroes(deck_id) == [DORI_NAME]


@pytest.mark.parametrize("button", ["Save rule", "Cancel"])
def test_new_card_add_rule(
    clean_app: None, clean_db: CardDatabase, button: str
) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    app = click_key(open_deck(deck_id), f"nc_add_{new}_{BRAVO_NAME}")
    assert app.session_state[state.OPEN_MATCHUP] == pk(BRAVO_NAME)
    editor = app.session_state[state.RULE_EDITOR]
    (line,) = editor.draft.lines
    assert (line.side, line.key, line.count) == (Side.ADD, new, 1)
    # No flag while the hero rule is edited.
    assert f"mu_nc_add_{new}" not in new_card_keys(app)
    assert len(services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules) == 1
    app = click(app, button)
    saved = button == "Save rule"
    assert len(services.matchup_rules(deck_id, pk(BRAVO_NAME)).hero_rules) == 1 + saved
    assert (f"mu_nc_add_{new}" in new_card_keys(app)) is not saved
    assert suggested_heroes(deck_id) == sorted(
        [DORI_NAME] if saved else [BRAVO_NAME, DORI_NAME]
    )


@pytest.mark.parametrize("page", ["deck", "matchup"])
def test_new_card_dismiss_after_the_deck_is_deleted(
    clean_app: None, clean_db: CardDatabase, page: str
) -> None:
    deck_id = new_card_deck(clean_db)
    new = SIDE_FILLERS[0]
    on_page = page == "matchup"
    app = open_page(deck_id) if on_page else open_deck(deck_id)
    services.delete_deck(deck_id)
    key = f"mu_nc_dismiss_{new}" if on_page else f"nc_dismiss_{new}"
    click_key(app, key)  # asserts there is no exception
