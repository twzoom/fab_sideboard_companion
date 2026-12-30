"""Read a parsed decklist registration pdf for the scoring set.

Only the cards, the hero and the plans' lines go on: names, notes and the deck
link of the exports are dropped here.
"""

from collections import Counter
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.hero_names import HeroAliases
from fab_sideboard_companion.domain.loadout import NeedsChoice, derive_default
from fab_sideboard_companion.importers import build_deck
from fab_sideboard_companion.importers.scoring.reading import (
    ReadDeck,
    ScoringImportError,
    read_opponent,
    scoring_deck,
)
from fab_sideboard_companion.importers.scoring.schema import (
    ScoringMatchup,
    Split,
    SplitKind,
    card_list,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Iterable

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.importers import ParsedExports
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup


def _net(matchup: FabraryMatchup) -> Counter[CardKey]:
    """Return the matchup's net change per card (a card may be on two lines)."""
    net: Counter[CardKey] = Counter()
    for change in matchup.changes:
        net[change.key] += change.delta
    return net


def _split(
    decklist: DeckList, matchups: Iterable[FabraryMatchup], database: CardDatabase
) -> Split:
    """Return how well the matchup sizes confirm the inferred split.

    ``ImportedDeck.split_notes`` can't tell: they skip a matchup that lost a
    line. Here such a matchup makes the split unconfirmed.
    """
    surpluses: set[int] = set()
    for matchup in matchups:
        if matchup.warnings:
            return Split(kind=SplitKind.INFERRED)
        moved = sum(
            delta
            for key, delta in _net(matchup).items()
            if database.get(key).counts_in_match_deck
        )
        surpluses.add(decklist.match_deck_count + moved - matchup.deck_size)
    if surpluses == {0}:
        return Split(kind=SplitKind.EXACT)
    if len(surpluses) == 1 and (surplus := surpluses.pop()) > 0:
        return Split(kind=SplitKind.INFERRED, extra_main=surplus)
    return Split(kind=SplitKind.INFERRED)


def _unknown_equipment(
    decklist: DeckList, matchups: Iterable[FabraryMatchup], database: CardDatabase
) -> dict[CardKey, int]:
    """Return the main equipment that may as well be sideboard equipment.

    The export merges both, so an item no matchup moves lands in main. That is
    certain only when nothing else competes for its slot.
    """
    main = decklist.default_loadout
    derived = derive_default(main, database, decklist.hero)
    if not isinstance(derived, NeedsChoice):
        return {}
    moved = {change.key for matchup in matchups for change in matchup.changes}
    competing = {key for conflict in derived.options for key in conflict.candidates}
    return {key: main[key] for key in competing - moved}


def read_exports(
    database: CardDatabase,
    parsed: ParsedExports,
    *,
    updated: dt.date,
    fmt: Format | None = None,
    aliases: HeroAliases | None = None,
) -> ReadDeck:
    """Read a deck from a parsed registration pdf (``importers.parse_exports``).

    A card list txt parsed along with it settles the names and the format the
    pdf leaves open; ``fmt`` settles the format of a pdf alone. ``updated`` is when the
    deck was last changed. A matchup whose name isn't clearly one opponent
    (``read_opponent``) is left out with a note, after it was used for the split.

    Raises:
        ScoringImportError: no pdf, a format left open, or no matchup that can
            be read (the error's ``notes`` say why).
        ImportFailedError: as ``build_deck``.

    """
    if parsed.pdf is None:
        raise ScoringImportError(["A decklist registration pdf is needed."])
    built = build_deck(database, parsed, fmt=fmt or parsed.format)
    if built.format is None:
        options = ", ".join(built.format_options)
        msg = f"The exports leave the format open ({options}): name it."
        raise ScoringImportError([msg])
    decklist = built.decklist
    heroes = database.heroes(built.format)
    names = aliases or HeroAliases({})
    notes = list(built.warnings)
    matchups: list[ScoringMatchup] = []
    for matchup in built.matchups:
        notes.extend(matchup.warnings)
        opponent = read_opponent(
            matchup.name, heroes, aliases=names, mirror=decklist.hero
        )
        if opponent is None:
            notes.append(f"matchup {matchup.name!r}: no clear opponent; left out")
            continue
        net = _net(matchup)
        matchups.append(
            ScoringMatchup(
                opponent=opponent.key,
                turn_order=opponent.turn_order or matchup.turn_order.preference,
                deck_size=matchup.deck_size,
                cards_in=card_list(+net),
                cards_out=card_list(-net),
            )
        )
    if not matchups:
        raise ScoringImportError(["No matchup of the pdf can be read."], notes)
    return ReadDeck(
        hero=decklist.hero,
        format=built.format,
        updated=updated,
        deck=scoring_deck(
            decklist,
            _split(decklist, built.matchups, database),
            matchups,
            unknown_equipment=_unknown_equipment(decklist, built.matchups, database),
        ),
        notes=tuple(notes),
    )
