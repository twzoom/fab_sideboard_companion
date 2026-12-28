"""Tests of the tag services."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rules import HeroScope, Rule
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import CombinedTag, DeckTags
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from tests.factories import cut_tag
from tests.services.services_helpers import (
    DORI_NAME,
    DORINTHEA,
    KAYO_NAME,
    SINK,
    import_new,
)

if TYPE_CHECKING:
    from collections.abc import Callable


STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)


# --- Tags -------------------------------------------------------------------------


def test_tag_writers_round_trip(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow", " fast "])
    services.set_core(deck_id, SINK, locked=True)
    view = services.tags_view(deck_id)
    assert view is not None
    row = next(r for r in view.rows if r.key == SINK)
    assert row.roles == ("fast", "slow")
    assert row.core
    assert [o.tag for o in view.options][:3] == ["core", "fast", "slow"]
    services.set_role_tags(deck_id, SINK, ["fast"])
    services.set_core(deck_id, SINK, locked=False)
    view = services.tags_view(deck_id)
    assert view is not None
    assert "slow" not in {o.tag for o in view.options}
    assert "core" not in {o.tag for o in view.options}


def test_edited_combined_tag_follows_in_rules_and_statistics(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    red = TagFormula(op="all", parts=("pitch:1",))
    services.add_combined_tag(deck_id, "Red", red)
    rule = Rule(
        id="01968a2e-4c1d-7a3b-9f00-0123456789aa",
        scope=HeroScope(hero=CardKey(KAYO_NAME)),
        lines=(cut_tag("Red"),),
        priority=0,
    )
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        plans.save_rule(session, deck, rule)
        plans.save_stat_tags(session, deck, ["core", "Red"])
        session.commit()

    def stored() -> tuple[object, ...]:
        with get_session(library.engine) as session:
            deck = repo.get_deck(session, deck_id)
            (found,) = plans.list_rules(session, deck)
            tags = plans.load_tags(session, deck)
            return found.lines, plans.load_stat_tags(session, deck), tags

    before = stored()
    typo = TagFormula(op="all", parts=("typo",))
    with pytest.raises(ValueError, match="'typo'"):
        services.edit_combined_tag(deck_id, "Red", "Attacks", typo)
    assert stored() == before
    attack = TagFormula(op="any", parts=("pitch:1", "type:attack"))
    services.edit_combined_tag(deck_id, "Red", "Attacks", attack)
    lines, stats, tags = stored()
    assert (lines, stats) == ((cut_tag("Attacks"),), ("core", "Attacks"))
    assert isinstance(tags, DeckTags)
    assert tags.combined == {CombinedTag("Attacks", attack)}
    assert SINK in tags.ranking("Attacks")
    with pytest.raises(ValueError, match="used by 1 rule"):
        services.delete_combined_tag(deck_id, "Attacks")


def test_move_ranked_round_trips(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow"])
    services.set_role_tags(deck_id, STEELBLADE, ["slow"])
    view = services.tags_view(deck_id)
    assert view is not None
    first = view.rankings["slow"][0].key
    services.move_ranked(deck_id, "slow", first, 1)
    again = services.tags_view(deck_id)
    assert again is not None
    assert again.rankings["slow"][1].key == first
    with pytest.raises(IndexError):
        services.move_ranked(deck_id, "slow", first, 5)


@pytest.mark.parametrize("name", ["kw:x", "core", "  "])
def test_refused_role_tag_writes_nothing(
    library: services.core.Library, text_export: Callable[..., str], name: str
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow"])
    with pytest.raises(ValueError, match=r"core|inferred|blank"):
        services.set_role_tags(deck_id, SINK, ["slow", name])
    view = services.tags_view(deck_id)
    assert view is not None
    assert next(r for r in view.rows if r.key == SINK).roles == ("slow",)


def test_tags_view_is_none_when_the_decklist_is_unreadable(
    library: services.core.Library,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    text_export: Callable[..., str],
) -> None:
    deck_id = import_new(text_export())
    assert services.tags_view(deck_id) is not None
    fewer = CardDatabase(
        {c.key: c for c in db if c.key != DORINTHEA}, version="sample-2"
    )
    monkeypatch.setattr(
        services.core, "library", lambda: services.core.Library(library.engine, fewer)
    )
    assert services.tags_view(deck_id) is None


def _groups(library: services.core.Library, deck_id: int) -> dict[str, list[str]]:
    """Return the heroes of each stored opponent tag."""
    with get_session(library.engine) as session:
        tags = plans.load_tags(session, repo.get_deck(session, deck_id))
    groups: dict[str, list[str]] = {}
    for hero, tag in sorted(tags.opponent):
        groups.setdefault(tag, []).append(hero.name)
    return groups


def test_opponent_tag_writers_round_trip(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    assert services.add_opponent_tag(deck_id, " aggro ", [KAYO_NAME, DORI_NAME]) == (
        "aggro",
        (),
    )
    assert _groups(library, deck_id) == {"aggro": [DORI_NAME, KAYO_NAME]}
    services.set_opponent_heroes(deck_id, "aggro", [KAYO_NAME])
    assert _groups(library, deck_id) == {"aggro": [KAYO_NAME]}
    services.set_opponent_heroes(deck_id, "aggro", [])  # the last hero: tag gone
    assert _groups(library, deck_id) == {}


def test_add_opponent_tag_refuses_no_hero_or_blank(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    with pytest.raises(ValueError, match="at least one hero"):
        services.add_opponent_tag(deck_id, "aggro", [])
    with pytest.raises(ValueError, match="blank"):
        services.add_opponent_tag(deck_id, "  ", [KAYO_NAME])
    assert _groups(library, deck_id) == {}


def test_rename_opponent_tag_and_refusal(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    services.add_opponent_tag(deck_id, "slow", [DORI_NAME])
    before = _groups(library, deck_id)
    with pytest.raises(ValueError, match="already in use"):
        services.rename_opponent_tag(deck_id, "aggro", "slow")
    assert _groups(library, deck_id) == before
    with get_session(library.engine) as session:
        assert plans.list_rules(session, repo.get_deck(session, deck_id)) == ()
    assert services.rename_opponent_tag(deck_id, "aggro", " fast ") == "fast"
    assert list(_groups(library, deck_id)) == ["slow", "fast"]
