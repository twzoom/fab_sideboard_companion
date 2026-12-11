"""Pure builders of the Tags tab's views (no Streamlit): card rows, rankings.

``services.tags_view`` reads the library and calls these; the screen only
draws what they return. Counts follow the deck page: a card's Main count is
its main-deck or default-loadout copies, its Side count its sideboard copies
(a Demi-Hero shows "-" in Main and its Demi-Hero copies in Side).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.rules import TagTarget
from fab_sideboard_companion.domain.tag_stats import stat_label, tag_label
from fab_sideboard_companion.domain.tags import CORE, PREFIXES, TURN_ORDER_TAGS
from fab_sideboard_companion.domain.targets import Target, TargetKind
from fab_sideboard_companion.engine.matching import rule_label

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.rules import Rule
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
    used_by: Mapping[str, tuple[str, ...]]
    """Labels of the rules whose tag swaps name the tag (any scope)."""
    opponent: OpponentSection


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


def used_by(
    rules: Iterable[Rule], tag: str, role_names: Collection[str] = ()
) -> tuple[str, ...]:
    """Return the labels of the rules whose tag swaps name ``tag``."""
    return tuple(
        rule_label(rule, role_names)
        for rule in rules
        if any(
            isinstance(line.target, TagTarget) and line.target.tag == tag
            for line in rule.lines
        )
    )


def used_by_text(labels: Iterable[str]) -> str:
    """Return the "Used by" caption text."""
    found = list(labels)
    if not found:
        return "Not used by a rule"
    return "Used by: " + ", ".join(f'"{name}"' for name in found)


@dataclass(frozen=True)
class OpponentTag:
    """One opponent tag: its heroes (names) and how many general rules name it."""

    tag: str
    heroes: tuple[str, ...]
    rules: int
    builtin: bool = False
    """A turn-order tag: always listed, never renamed."""
    targeted: bool = False
    """A tag matchup targets it."""

    @property
    def used_text(self) -> str:
        """Return "used by N rules" (or "not used by a rule").

        A built-in tag's text starts with "sets turn order · ".
        """
        if not self.rules:
            used = "not used by a rule"
        else:
            used = f"used by {self.rules} rule" + ("" if self.rules == 1 else "s")
        return f"sets turn order · {used}" if self.builtin else used


@dataclass(frozen=True)
class OpponentSection:
    """The Opponent tags section: tags, and the heroes a tag can be given."""

    tags: tuple[OpponentTag, ...]
    hero_options: tuple[str, ...]


def opponent_section(
    tags: DeckTags,
    legal_heroes: Iterable[str],
    rules: Iterable[Rule],
    targeted: frozenset[str] = frozenset(),
) -> OpponentSection:
    """Return the opponent tags and the hero options.

    The built-in turn-order tags come first, with or without heroes, then the
    others sorted case-insensitively, the tags in ``targeted`` (those a matchup
    targets) among them even without a hero. Options are the format's legal heroes plus any hero already tagged, by name.
    """
    rule_list = list(rules)
    found = []
    own = sorted(
        (tags.opponent_tag_names | targeted) - TURN_ORDER_TAGS.keys(),
        key=lambda n: (n.casefold(), n),
    )
    for name in (*TURN_ORDER_TAGS, *own):
        heroes = sorted(h.name for h, n in tags.opponent if n == name)
        listed = CardKey(Target(TargetKind.TAG, name).name)
        count = sum(
            1
            for rule in rule_list
            if rule.condition is not None
            and (
                name in rule.condition.opponent_tags or listed in rule.condition.heroes
            )
        )
        found.append(
            OpponentTag(
                name,
                tuple(heroes),
                count,
                builtin=name in TURN_ORDER_TAGS,
                targeted=name in targeted,
            )
        )
    tagged = {h.name for h, _ in tags.opponent}
    options = sorted(set(legal_heroes) | tagged)
    return OpponentSection(tuple(found), tuple(options))


def build(
    decklist: DeckList,
    tags: DeckTags,
    inferred: Mapping[CardKey, frozenset[str]],
    rules: Iterable[Rule],
    legal_heroes: Iterable[str] = (),
) -> TagsView:
    """Return the whole Tags tab view."""
    rule_list = list(rules)
    options = ranking_options(tags)
    return TagsView(
        rows=card_tag_rows(decklist, tags, inferred),
        role_options=tuple(sorted(tags.role_tag_names)),
        options=options,
        rankings={o.tag: ranking_rows(o.tag, decklist, tags) for o in options},
        used_by={
            o.tag: used_by(rule_list, o.tag, tags.role_tag_names) for o in options
        },
        opponent=opponent_section(tags, legal_heroes, rule_list),
    )
