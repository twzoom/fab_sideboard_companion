"""Edits made at the same time all count (``services.core._write_session``).

On a database file: the in-memory library of the other tests is one connection.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.rules import GENERAL, Condition, Rule, new_rule_id
from fab_sideboard_companion.services.matchups import set_rule_enabled
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import dispose_engines, get_engine, get_session
from fab_sideboard_companion.store.models import Deck
from tests.factories import cut_tag, put_tag
from tests.services.services_helpers import (
    BRAVO_NAME,
    _hero_rule,
    _store,
    create_matchup,
    general_rules,
    import_new,
    pk,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.matchup import Matchup

AT_ONCE = 8


@pytest.fixture
def filed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db: CardDatabase
) -> Iterator[services.core.Library]:
    """Point the services at a library in a file, one connection per thread."""
    engine = get_engine(tmp_path / "library.db")
    Deck.metadata.create_all(engine)
    found = services.core.Library(engine, db)
    monkeypatch.setattr(services.core, "library", lambda: found)
    yield found
    dispose_engines()


@pytest.fixture
def deck(filed: services.core.Library, text_export: Callable[..., str]) -> int:
    return import_new(text_export())


def _at_once(edits: list[Callable[[], object]]) -> None:
    """Run the edits at the same time, each in its own thread."""
    start = Barrier(len(edits))

    def run(edit: Callable[[], object]) -> None:
        start.wait()
        edit()

    with ThreadPoolExecutor(len(edits)) as pool:
        list(pool.map(run, edits))


def _matchup(library: services.core.Library, deck_id: int) -> Matchup:
    with get_session(library.engine) as session:
        deck = repo.get_deck(session, deck_id)
        found = plans.get_matchup(session, deck, pk(BRAVO_NAME))
    assert found is not None
    return found


def test_core_locks(deck: int) -> None:
    view = services.tags_view(deck)
    assert view is not None
    keys = [row.key for row in view.rows][:AT_ONCE]
    assert len(keys) > 3

    _at_once(
        [lambda key=key: services.set_core(deck, key, locked=True) for key in keys]
    )

    view = services.tags_view(deck)
    assert view is not None
    assert {row.key for row in view.rows if row.core} >= set(keys)


def test_statistics(filed: services.core.Library, deck: int) -> None:
    tags = ["type:action", "pitch:0", "pitch:1", "pitch:2", "pitch:3"]

    _at_once([lambda tag=tag: services.add_stat_tag(deck, tag) for tag in tags])

    with get_session(filed.engine) as session:
        stored = plans.load_stat_tags(session, repo.get_deck(session, deck))
    assert Counter(stored) == Counter(tags)


def test_matchup_switches_and_fields(filed: services.core.Library, deck: int) -> None:
    create_matchup(deck, BRAVO_NAME)
    ids = [new_rule_id() for _ in range(3)]
    _store(filed, deck, *(_hero_rule(i, BRAVO_NAME, n) for n, i in enumerate(ids)))
    plan = pk(BRAVO_NAME)
    prints = [digit * 64 for digit in "abc"]

    _at_once(
        [
            *(lambda i=i: set_rule_enabled(deck, plan, i, enabled=False) for i in ids),
            *(lambda p=p: services.acknowledge(deck, plan, p) for p in prints),
            lambda: services.set_note(deck, plan, "typed"),
        ]
    )

    found = _matchup(filed, deck)
    assert found.disabled_rule_ids == set(ids)
    assert found.acknowledged_fingerprints == set(prints)
    assert found.note == "typed"


def test_counts_of_a_shared_rule(filed: services.core.Library, deck: int) -> None:
    lines = [(put_tag if n % 2 else cut_tag)(f"tag{n}") for n in range(AT_ONCE)]
    condition = Condition(opponent_tags=frozenset({"aggro"}))
    rule = Rule(
        id=new_rule_id(),
        scope=GENERAL,
        condition=condition,
        lines=tuple(lines),
        priority=0,
    )
    _store(filed, deck, rule)
    who = services.Who(opponent_tags=frozenset({"aggro"}))

    _at_once(
        [
            lambda n=n: services.edit_shared_rule(deck, rule.id, who, {n: 2})
            for n in range(AT_ONCE)
        ]
    )

    (stored,) = general_rules(deck)
    assert [line.count for line in stored.lines] == [2] * AT_ONCE


def test_hero_aliases(filed: services.core.Library) -> None:
    names = [f"Alias {number}" for number in range(AT_ONCE)]

    _at_once([lambda n=n: services.add_hero_alias(BRAVO_NAME, n) for n in names])

    assert set(services.core.hero_aliases().aliases(BRAVO_NAME)) >= set(names)
