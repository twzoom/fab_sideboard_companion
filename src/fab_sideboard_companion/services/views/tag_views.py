"""Pure builders of the Tags tab's views: card rows, rankings, combined tags.

``services.tags_view`` reads the library and calls these; the screen only
draws what they return. Counts follow the deck page: a card's Main count is
its main-deck or default-loadout copies, its Side count its sideboard copies
(a Demi-Hero shows "-" in Main and its Demi-Hero copies in Side).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.tag_stats import tag_label
from fab_sideboard_companion.domain.tags import CORE, PREFIXES
lazy from fab_sideboard_companion.domain.cards import CardKey

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.tag_formula import TagFormula
    from fab_sideboard_companion.domain.tags import DeckTags

KIND_LOCK = "lock"
KIND_ROLE = "role"
KIND_COMBINED = "combined"
KIND_INFERRED = "inferred"
_KIND_ORDER = {KIND_LOCK: 0, KIND_ROLE: 1, KIND_COMBINED: 2, KIND_INFERRED: 3}


@dataclass(frozen=True)
class CardTagRow:
    """One card of the Card tags table."""

    key: CardKey
    main: int
    side: int
    core: bool
    roles: tuple[str, ...]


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
        """Return "tag label · role|combined|inferred|lock · N cards"."""
        noun = "card" if self.cards == 1 else "cards"
        return f"{self.shown or self.tag} · {self.kind} · {self.cards} {noun}"


@dataclass(frozen=True)
class RankingRow:
    """One ranked card: ``main`` is ``None`` for a Demi-Hero (shown as "-")."""

    key: CardKey
    main: int | None
    side: int
    locked: bool


@dataclass(frozen=True)
class CombinedTagView:
    """One combined tag; its cards are the ranking of ``name`` (none: no ranking)."""

    name: str
    formula: TagFormula
    text: str
    """The formula to read, ``draconic AND (attack OR slow)``."""
    missing: tuple[str, ...]
    """How the named tags read that no card of the deck has."""


@dataclass(frozen=True)
class FormulaOption:
    """One tag a formula can name; ``label`` is how it reads (``tag_label``)."""

    tag: str
    kind: str
    label: str


@dataclass(frozen=True)
class TagsView:
    """Everything the Tags tab shows for one deck."""

    rows: tuple[CardTagRow, ...]
    options: tuple[RankingOption, ...]
    rankings: Mapping[str, tuple[RankingRow, ...]]
    combined: tuple[CombinedTagView, ...]
    formula_options: tuple[FormulaOption, ...]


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


def card_tag_rows(decklist: DeckList, tags: DeckTags) -> tuple[CardTagRow, ...]:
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
            )
        )
    return tuple(rows)


def _prefix_rank(tag: str) -> tuple[int, str]:
    prefix = tag.partition(":")[0]
    rank = PREFIXES.index(prefix) if prefix in PREFIXES else len(PREFIXES)
    return rank, tag


def ranking_options(tags: DeckTags) -> tuple[RankingOption, ...]:
    """Return the ranked tags: ``core``, role tags, combined tags, inferred ones.

    Your own tags sort by name; inferred tags by ``PREFIXES`` order, then name.
    """
    own = tags.own_tag_names
    options = []
    for ranking in tags.rankings:
        if ranking.tag == CORE:
            kind = KIND_LOCK
        elif ranking.tag in own:
            kind = own_kind(tags, ranking.tag)
        else:
            kind = KIND_INFERRED
        shown = tag_label(ranking.tag, own)
        options.append(RankingOption(ranking.tag, kind, len(ranking.order), shown))
    return tuple(sorted(options, key=option_order))


def own_kind(tags: DeckTags, tag: str) -> str:
    """Return the kind of one of ``DeckTags.own_tag_names``."""
    return KIND_COMBINED if tag in tags.combined_names else KIND_ROLE


def unranked_options(tags: DeckTags) -> tuple[RankingOption, ...]:
    """Return your own tags that no card of the deck has now."""
    ranked = {ranking.tag for ranking in tags.rankings}
    return tuple(
        RankingOption(name, own_kind(tags, name), 0)
        for name in sorted(tags.own_tag_names - ranked)
    )


def combined_views(tags: DeckTags) -> tuple[CombinedTagView, ...]:
    """Return the combined tags by name."""
    own = tags.own_tag_names
    ranked = {ranking.tag for ranking in tags.rankings}

    def label(tag: str) -> str:
        return tag_label(tag, own)

    return tuple(
        CombinedTagView(
            name=combined.name,
            formula=combined.formula,
            text=combined.formula.text(label),
            missing=tuple(label(t) for t in sorted(combined.formula.names() - ranked)),
        )
        for combined in sorted(tags.combined, key=lambda c: c.name)
    )


def formula_options(tags: DeckTags) -> tuple[FormulaOption, ...]:
    """Return the tags a formula can name, in the order of ``ranking_options``.

    Every tag a card of the deck has but ``core``, and your own tags without one.
    """
    own = tags.own_tag_names
    options = sorted(
        (*ranking_options(tags), *unranked_options(tags)), key=option_order
    )
    return tuple(
        FormulaOption(option.tag, option.kind, tag_label(option.tag, own))
        for option in options
        if option.kind != KIND_LOCK
    )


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
    for key in tags.ranking(tag).order:
        main, side = _counts(decklist, key)
        demi = decklist.demi_heroes[key]
        rows.append(
            RankingRow(
                key=key,
                main=None if demi and not main else main,
                side=side or demi,
                locked=key in tags.core,
            )
        )
    return tuple(rows)


def build(decklist: DeckList, tags: DeckTags) -> TagsView:
    """Return the whole Tags tab view."""
    options = ranking_options(tags)
    return TagsView(
        rows=card_tag_rows(decklist, tags),
        options=options,
        rankings={o.tag: ranking_rows(o.tag, decklist, tags) for o in options},
        combined=combined_views(tags),
        formula_options=formula_options(tags),
    )
