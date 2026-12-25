"""Pure builders of the Tags tab's views: card rows, rankings.

``services.tags_view`` reads the library and calls these; the screen only
draws what they return. Counts follow the deck page: a card's Main count is
its main-deck or default-loadout copies, its Side count its sideboard copies
(a Demi-Hero shows "-" in Main and its Demi-Hero copies in Side).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.tag_stats import stat_label, tag_label
from fab_sideboard_companion.domain.tags import CORE, PREFIXES
lazy from fab_sideboard_companion.domain.cards import CardKey

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.tags import DeckTags

KIND_LOCK = "lock"
KIND_ROLE = "role"
KIND_INFERRED = "inferred"
_KIND_ORDER = {KIND_LOCK: 0, KIND_ROLE: 1, KIND_INFERRED: 2}


@dataclass(frozen=True)
class CardTagRow:
    """One card of the Card tags table."""

    key: CardKey
    main: int
    side: int
    core: bool
    roles: tuple[str, ...]
    inferred: tuple[str, ...]


@dataclass(frozen=True)
class RankingOption:
    """One tag the Rankings selectbox offers."""

    tag: str
    kind: str
    cards: int
    shown: str = ""
    """How the tag reads (``tag_label``); empty: the tag itself."""

    @property
    def label(self) -> str:
        """Return "tag label · role|inferred|lock · N cards"."""
        noun = "card" if self.cards == 1 else "cards"
        return f"{self.shown or self.tag} · {self.kind} · {self.cards} {noun}"


@dataclass(frozen=True)
class RankingRow:
    """One ranked card: ``main`` is ``None`` for a Demi-Hero (shown as "-")."""

    position: int
    key: CardKey
    main: int | None
    side: int
    locked: bool


@dataclass(frozen=True)
class TagsView:
    """Everything the Tags tab shows for one deck."""

    rows: tuple[CardTagRow, ...]
    role_options: tuple[str, ...]
    """Every role tag in use, sorted: the multi-selects' options."""
    options: tuple[RankingOption, ...]
    rankings: Mapping[str, tuple[RankingRow, ...]]


def _counts(decklist: DeckList, key: CardKey) -> tuple[int, int]:
    main = decklist.main[key] or decklist.default_loadout[key]
    side = decklist.side_cards[key] or decklist.side_equipment[key]
    return main, side


def row_keys(decklist: DeckList) -> list[CardKey]:
    """Return the card-tag rows' cards, in order.

    Main-deck cards, main equipment and weapons, sideboard-only deck cards,
    sideboard-only equipment and weapons; each group by ``CardKey``. A card in
    main and the sideboard is one row. The hero and Demi-Heroes get none.
    """
    groups = (
        decklist.main,
        decklist.default_loadout,
        decklist.side_cards,
        decklist.side_equipment,
    )
    seen: set[CardKey] = set()
    keys: list[CardKey] = []
    for group in groups:
        fresh = sorted(set(group) - seen)
        seen.update(fresh)
        keys.extend(fresh)
    return keys


def card_tag_rows(
    decklist: DeckList, tags: DeckTags, inferred: Mapping[CardKey, frozenset[str]]
) -> tuple[CardTagRow, ...]:
    """Return one row per card (see ``row_keys``) with its tags."""
    rows = []
    for key in row_keys(decklist):
        main, side = _counts(decklist, key)
        rows.append(
            CardTagRow(
                key=key,
                main=main,
                side=side,
                core=key in tags.core,
                roles=tuple(sorted(tags.role_tags(key))),
                inferred=tuple(sorted(inferred.get(key, frozenset()), key=_label_rank)),
            )
        )
    return tuple(rows)


def _prefix_rank(tag: str) -> tuple[int, str]:
    prefix = tag.partition(":")[0]
    rank = PREFIXES.index(prefix) if prefix in PREFIXES else len(PREFIXES)
    return rank, tag


def _label_rank(tag: str) -> tuple[int, str]:
    """Sort key of an inferred tag: ``PREFIXES`` order, then its label."""
    return _prefix_rank(tag)[0], stat_label(tag)


def ranking_options(tags: DeckTags) -> tuple[RankingOption, ...]:
    """Return the ranked tags: ``core`` first, role tags, then inferred ones.

    Role tags sort by name; inferred tags by ``PREFIXES`` order, then name.
    """
    roles = tags.role_tag_names
    options = []
    for ranking in tags.rankings:
        if ranking.tag == CORE:
            kind = KIND_LOCK
        elif ranking.tag in roles:
            kind = KIND_ROLE
        else:
            kind = KIND_INFERRED
        shown = tag_label(ranking.tag, roles)
        options.append(RankingOption(ranking.tag, kind, len(ranking.order), shown))
    return tuple(sorted(options, key=option_order))


def option_order(option: RankingOption) -> tuple[int, int, str]:
    """Return the sort key of a tag option (the order of ``ranking_options``)."""
    if option.kind == KIND_INFERRED:
        return (_KIND_ORDER[option.kind], *_prefix_rank(option.tag))
    return (_KIND_ORDER[option.kind], 0, option.tag)


def ranking_rows(
    tag: str, decklist: DeckList, tags: DeckTags
) -> tuple[RankingRow, ...]:
    """Return the ranked cards of ``tag``, best first (Demi-Heroes included)."""
    rows = []
    for position, key in enumerate(tags.ranking(tag).order, start=1):
        main, side = _counts(decklist, key)
        demi = decklist.demi_heroes[key]
        rows.append(
            RankingRow(
                position=position,
                key=key,
                main=None if demi and not main else main,
                side=side or demi,
                locked=key in tags.core,
            )
        )
    return tuple(rows)


def build(
    decklist: DeckList,
    tags: DeckTags,
    inferred: Mapping[CardKey, frozenset[str]],
) -> TagsView:
    """Return the whole Tags tab view."""
    options = ranking_options(tags)
    return TagsView(
        rows=card_tag_rows(decklist, tags, inferred),
        role_options=tuple(sorted(tags.role_tag_names)),
        options=options,
        rankings={o.tag: ranking_rows(o.tag, decklist, tags) for o in options},
    )
