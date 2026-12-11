"""Tests of the tag services."""

from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_session
from tests.services.services_helpers import (
    DORI_NAME,
    DORINTHEA,
    HERO,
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
    assert view.role_options == ("fast", "slow")
    assert [o.tag for o in view.options][:3] == ["core", "fast", "slow"]
    services.set_role_tags(deck_id, SINK, ["fast"])
    services.set_core(deck_id, SINK, locked=False)
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.role_options == ("fast",)
    assert "slow" not in {o.tag for o in view.options}
    assert "core" not in {o.tag for o in view.options}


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


def test_rename_role_tag_updates_rankings(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.set_role_tags(deck_id, SINK, ["slow"])
    services.set_role_tags(deck_id, STEELBLADE, ["fast"])
    assert services.rename_role_tag(deck_id, "slow", " sluggish ") == "sluggish"
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.role_options == ("fast", "sluggish")
    assert [r.key for r in view.rankings["sluggish"]] == [SINK]
    with pytest.raises(ValueError, match="already in use"):
        services.rename_role_tag(deck_id, "sluggish", "fast")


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


def test_opponent_tag_writers_round_trip(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    assert services.add_opponent_tag(deck_id, " aggro ", [KAYO_NAME, DORI_NAME]) == (
        "aggro",
        (),
    )
    view = services.tags_view(deck_id)
    assert view is not None
    assert [(t.tag, t.heroes) for t in view.opponent.tags if not t.builtin] == [
        ("aggro", (DORI_NAME, KAYO_NAME))
    ]
    assert HERO.name in view.opponent.hero_options
    services.set_opponent_heroes(deck_id, "aggro", [KAYO_NAME])
    view = services.tags_view(deck_id)
    assert view is not None
    assert view.opponent.tags[-1].heroes == (KAYO_NAME,)
    services.set_opponent_heroes(deck_id, "aggro", [])  # the last hero: tag gone
    view = services.tags_view(deck_id)
    assert view is not None
    assert all(t.builtin for t in view.opponent.tags)


def test_add_opponent_tag_refuses_no_hero_or_blank(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    with pytest.raises(ValueError, match="at least one hero"):
        services.add_opponent_tag(deck_id, "aggro", [])
    with pytest.raises(ValueError, match="blank"):
        services.add_opponent_tag(deck_id, "  ", [KAYO_NAME])
    view = services.tags_view(deck_id)
    assert view is not None
    assert all(t.builtin for t in view.opponent.tags)


def test_rename_opponent_tag_and_refusal(
    library: services.core.Library, text_export: Callable[..., str]
) -> None:
    deck_id = import_new(text_export())
    services.add_opponent_tag(deck_id, "aggro", [KAYO_NAME])
    services.add_opponent_tag(deck_id, "slow", [DORI_NAME])
    before = services.tags_view(deck_id)
    with pytest.raises(ValueError, match="already in use"):
        services.rename_opponent_tag(deck_id, "aggro", "slow")
    assert services.tags_view(deck_id) == before
    with get_session(library.engine) as session:
        assert plans.list_rules(session, repo.get_deck(session, deck_id)) == ()
    assert services.rename_opponent_tag(deck_id, "aggro", " fast ") == "fast"
    view = services.tags_view(deck_id)
    assert view is not None
    assert [t.tag for t in view.opponent.tags if not t.builtin] == ["fast", "slow"]
