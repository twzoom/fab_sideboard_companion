"""Services: the all-matchups grid and sharing a swap with chosen matchups."""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import UnknownCardError
from fab_sideboard_companion.changes import plan_edit, shared_swap
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.rules import Side, shared_swap_line
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.engine.suggestions import read_shared_swaps
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.services import core
from fab_sideboard_companion.services.core import _cards, _session, _write_session
from fab_sideboard_companion.services.pdf_export import _hero_namer
from fab_sideboard_companion.services.views import (
    deck_views,
    grid_views,
    matchup_views,
)
from fab_sideboard_companion.store import repo, resolution

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.domain.loadout import Loadout
    from fab_sideboard_companion.domain.matchup import PlanKey
    from fab_sideboard_companion.domain.rules import Rule
    from fab_sideboard_companion.engine.deck_resolution import (
        DeckInputs,
        MatchupResult,
    )


def _signed(rule: Rule) -> int:
    """Return the shared swap's change: copies in are positive, cut ones negative."""
    line = shared_swap_line(rule)
    if line is None:
        msg = f"Rule {rule.id} is no shared swap"
        raise ValueError(msg)
    return line.count if line.side is Side.ADD else -line.count


def swap_views(
    inputs: DeckInputs, namer: HeroNamer
) -> tuple[grid_views.SharedSwapView, ...]:
    """Return every shared swap of the deck, with the plans it is on in."""
    found: list[grid_views.SharedSwapView] = []
    for rule in inputs.rules:
        line = shared_swap_line(rule)
        condition = rule.condition
        if line is None or line.key is None or condition is None:
            continue
        on = tuple(
            matchup.key
            for matchup in inputs.matchups
            if read_shared_swaps([rule], matchup)
        )
        heroes = sorted(condition.heroes, key=lambda h: namer.sort_key(h.name))
        found.append(
            grid_views.SharedSwapView(
                rule.id,
                line.key,
                _signed(rule),
                tuple(namer.title(h.name) for h in heroes),
                on,
            )
        )
    return tuple(found)


def _groups(
    results: Iterable[MatchupResult], inputs: DeckInputs, heroes: dict[CardKey, Card]
) -> tuple[grid_views.GridGroup, ...]:
    """Return the classes, talents and tags the column heroes have, with their plans."""
    found: dict[tuple[str, str], list[PlanKey]] = {}
    for result in results:
        hero = heroes[result.matchup.hero]
        facts = [("class or talent", s) for s in hero.supertypes | hero.essence]
        facts += [("tag", t) for t in inputs.tags.opponent_tags(hero.key)]
        for fact in facts:
            found.setdefault(fact, []).append(result.matchup.key)
    return tuple(
        grid_views.GridGroup(name, kind, tuple(group))
        for (kind, name), group in sorted(
            found.items(), key=lambda item: (item[0][1], item[0][0])
        )
    )


def _worn(loadout: Loadout, cards: CardDatabase) -> dict[str, list[CardKey]]:
    """Return the worn items by group, in the order and places the editor shows."""
    found: dict[str, list[CardKey]] = {}
    for line in deck_views.loadout_lines(loadout, cards):
        items = found.setdefault(line.group, [])
        if line.key is not None:
            items.append(line.key)
    return found


def _in_place(
    default: Sequence[CardKey], worn: Iterable[CardKey], size: int
) -> list[CardKey | None]:
    """Line up ``worn`` with the ``default`` items of one group, in ``size`` places.

    An unchanged item keeps its place; the others fill the free places in key
    order. Of two equal default items the last one stays, so the first place
    shows the change.
    """
    left = Counter(worn)
    places: list[CardKey | None] = [None] * size
    for place in reversed(range(len(default))):
        if left[default[place]]:
            places[place] = default[place]
            left[default[place]] -= 1
    rest = iter(sorted(left.elements()))
    return [next(rest, None) if key is None else key for key in places]


def _slots(
    shown: Sequence[MatchupResult], inputs: DeckInputs, cards: CardDatabase
) -> tuple[grid_views.GridSlot, ...]:
    """Return the places some plan or the default wears an item in."""
    if not shown:
        return ()
    default = _worn(shown[0].start.loadout, cards)
    loadouts = [result.resolved.config.loadout for result in shown]
    plans = [_worn(loadout, cards) for loadout in loadouts]
    # Most plans wear the same, and the options depend on the loadout only.
    known: dict[Loadout, dict[CardKey, tuple[CardKey, ...]]] = {}
    for result, loadout in zip(shown, loadouts, strict=True):
        if loadout not in known:
            known[loadout] = plan_edit.options_of(result, inputs.decklist, cards)
    slots: list[grid_views.GridSlot] = []
    for group in dict.fromkeys(name for worn in (default, *plans) for name in worn):
        start = default.get(group, [])
        size = max(len(worn.get(group, [])) for worn in (default, *plans))
        columns = [_in_place(start, worn.get(group, []), size) for worn in plans]
        for place in range(size):
            items = tuple(column[place] for column in columns)
            slots.append(
                grid_views.GridSlot(
                    group,
                    start[place] if place < len(start) else None,
                    items,
                    tuple(
                        () if key is None else known[loadout].get(key, ())
                        for key, loadout in zip(items, loadouts, strict=True)
                    ),
                )
            )
    return tuple(slots)


def matchup_grid(deck_id: int) -> grid_views.GridView | None:
    """Return the grid of the deck's hero plans against its deck cards.

    Archived plans and class, talent, tag or heroless plans are no columns. A
    default loadout that needs a choice gives a view with a ``message``;
    ``None`` when the decklist can't be read. Resolves every matchup once.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            results = resolution.resolve_all(
                session, deck_id, cards, today=core.today()
            )
            inputs = resolution.load_inputs(session, deck_id, cards)
        except LoadoutChoiceNeededError:
            return grid_views.GridView(message=matchup_views.CHOICE_MESSAGE)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        namer = _hero_namer(session, deck.format, cards)
        heroes = {card.key: card for card in cards.heroes(deck.format)}
    shown = sorted(
        (
            r
            for r in results
            if not r.matchup.archived
            and parse_target(r.matchup.hero.name) is None
            and r.matchup.hero in heroes
        ),
        key=lambda r: (namer.sort_key(r.matchup.hero.name), r.matchup.key),
    )
    swaps = grid_views.swap_index(swap_views(inputs, namer))
    decklist = inputs.decklist
    first = shown[0] if shown else None
    rows = tuple(
        grid_views.GridRow(
            key,
            decklist.main[key],
            decklist.side_cards[key],
            first.start.match_deck.get(key, 0) if first else 0,
            decklist.main[key] if first and key in first.tags.core else 0,
            tuple(r.resolved.config.match_deck.get(key, 0) for r in shown),
            tuple(swaps.of(key, r.matchup.key) for r in shown),
        )
        for key in sorted({*decklist.main, *decklist.side_cards})
    )
    return grid_views.GridView(
        columns=tuple(
            grid_views.GridColumn(
                r.matchup.key,
                r.matchup.key.display(namer.title(r.matchup.hero.name)),
                r.resolved.config.match_deck_count,
            )
            for r in shown
        ),
        rows=rows,
        equipment=_slots(shown, inputs, cards),
        swaps=swaps.views,
        groups=_groups(shown, inputs, heroes),
        deck_target=rules_for(deck.format).min_match_deck,
    )


def share_swap(
    deck_id: int, card: CardKey, change: int, chosen: Collection[PlanKey]
) -> str | None:
    """Share ``change`` copies of ``card`` with the ``chosen`` plans; commit.

    Returns:
        The shared swap's id; ``None`` when no swap is left.

    Raises:
        SharedSwapError: the swap can't be shared, with the reason.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        target = shared_swap.ShareTarget(session, _cards(), deck)
        rule_id = shared_swap.share_swap(target, card, change, chosen)
        session.commit()
    return rule_id


def share_swap_again(deck_id: int, swap_id: str, change: int) -> str | None:
    """Share ``swap_id``'s card again with ``change``, in the plans it is on in.

    Raises:
        SharedSwapError: no such shared swap, or it can't be shared again.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        inputs = resolution.load_inputs(session, deck_id, cards)
        namer = _hero_namer(session, deck.format, cards)
        swap = next((s for s in swap_views(inputs, namer) if s.id == swap_id), None)
        if swap is None:
            msg = "That swap is not shared any more"
            raise shared_swap.SharedSwapError(msg)
        target = shared_swap.ShareTarget(session, cards, deck)
        rule_id = shared_swap.share_swap(target, swap.card, change, swap.plans)
        session.commit()
    return rule_id
