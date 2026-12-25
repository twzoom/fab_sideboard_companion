"""Sideboard plan repository: a deck's tags, statistic tags, rules and matchups.

Same conventions as ``store/repo.py``: every function takes the ``Session``
first, flushes but never commits (the caller owns the transaction), and a
``deck`` argument must be loaded in that same session (``get_deck``), else
``ValueError`` before any change.

Values go in and come out as the domain values (``DeckTags``, ``Rule``,
``Matchup``, ``RulePair``, the statistic list as a tuple of tags); stored values are re-validated on load, so a bad
stored value raises the domain's validation error. Rules are stored as their
JSON (``Rule.to_json``); an edit updates that JSON in place, so the rule's
disabled-set and pair rows stay. Deleting a rule (``delete_rule``) or a deck
(``repo.delete_deck``) relies on the database's ``ON DELETE CASCADE`` and is
refused on a connection with foreign keys off.

Sets are replaced with a bulk ``DELETE`` before the new rows are added: the
unit of work inserts before it deletes, so a delete and re-add of the same
unique row in one flush would fail.

Every writer stamps the deck's ``modified_at`` (``repo.touch_deck``), except
``set_archived`` and the notice writers.
"""

from typing import TYPE_CHECKING

from sqlalchemy import and_, delete
from sqlmodel import col, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import NoticeKind, Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.rules import (
    MAX_PRIORITY,
    Rule,
    RulePair,
    rule_order,
)
from fab_sideboard_companion.domain.tag_rename import (
    rename_opponent_tag_in_rule,
    rename_role_tag_in_rule,
)
from fab_sideboard_companion.domain.tag_stats import (
    check_stat_tags,
    is_role_stat,
    prune_stats,
    rename_stat,
)
from fab_sideboard_companion.domain.tags import (
    DeckTags,
    TagRanking,
    opponent_tag_name,
    role_tag_name,
)
from fab_sideboard_companion.domain.targets import Target, TargetKind, targeted_tags
from fab_sideboard_companion.store import new_cards, pending
from fab_sideboard_companion.store._session import (
    check_session,
    flushed_id,
    require_foreign_keys,
)
from fab_sideboard_companion.store.models import (
    AckFingerprintRow,
    CoreCardRow,
    DisabledRuleRow,
    ImportWarningRow,
    MatchupNoticeRow,
    MatchupRow,
    OpponentTagRow,
    PairAckRow,
    RankingRow,
    RoleTagRow,
    RuleRow,
    StatTagRow,
)
from fab_sideboard_companion.store.repo import touch_deck

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from sqlalchemy import ColumnElement
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck


class RuleNotFoundError(LookupError):
    """The deck has no rule with the given id."""


class MatchupNotFoundError(LookupError):
    """The deck has no such matchup."""


class DuplicateMatchupError(ValueError):
    """The deck already has that plan against the hero (custom names by case)."""


def _deck_id(session: Session, deck: Deck) -> int:
    check_session(session, deck)
    return flushed_id(deck)


# --- Tags ---------------------------------------------------------------------


def load_tags(session: Session, deck: Deck) -> DeckTags:
    """Return the deck's role tags, core lock, opponent tags and rankings.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored value is invalid (``DeckTags`` validation).

    """
    deck_id = _deck_id(session, deck)
    roles = session.exec(select(RoleTagRow).where(RoleTagRow.deck_id == deck_id))
    cores = session.exec(select(CoreCardRow).where(CoreCardRow.deck_id == deck_id))
    opponents = session.exec(
        select(OpponentTagRow).where(OpponentTagRow.deck_id == deck_id)
    )
    ranked = session.exec(
        select(RankingRow)
        .where(RankingRow.deck_id == deck_id)
        .order_by(col(RankingRow.tag), col(RankingRow.position))
    )
    orders: dict[str, list[CardKey]] = {}
    for row in ranked:
        orders.setdefault(row.tag, []).append(CardKey(row.name, Pitch(row.pitch)))
    return DeckTags(
        role=frozenset((CardKey(r.name, Pitch(r.pitch)), r.tag) for r in roles),
        core=frozenset(CardKey(r.name, Pitch(r.pitch)) for r in cores),
        opponent=frozenset((CardKey(r.hero_name), r.tag) for r in opponents),
        rankings=frozenset(
            TagRanking(tag, tuple(keys)) for tag, keys in orders.items()
        ),
    )


def save_tags(session: Session, deck: Deck, tags: DeckTags) -> None:
    """Replace everything ``load_tags`` returns for the deck with ``tags``; flush.

    Rankings are stored in their order. Statistic entries that are role tags no
    longer in use are dropped (``domain.tag_stats.prune_stats``); inferred tags
    and ``core`` stay.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            a ranking has no cards (``sync_rankings`` never makes one).

    """
    deck_id = _deck_id(session, deck)
    empty = sorted(r.tag for r in tags.rankings if not r.order)
    if empty:
        msg = f"An empty ranking can't be stored (drop it instead): {empty}"
        raise ValueError(msg)
    for table in (RoleTagRow, CoreCardRow, OpponentTagRow, RankingRow):
        session.exec(delete(table).where(col(table.deck_id) == deck_id))
    touch_deck(deck)
    session.add_all(
        RoleTagRow(deck_id=deck_id, name=key.name, pitch=key.pitch.value, tag=tag)
        for key, tag in tags.role
    )
    session.add_all(
        CoreCardRow(deck_id=deck_id, name=key.name, pitch=key.pitch.value)
        for key in tags.core
    )
    session.add_all(
        OpponentTagRow(deck_id=deck_id, hero_name=hero.name, tag=tag)
        for hero, tag in tags.opponent
    )
    session.add_all(
        RankingRow(
            deck_id=deck_id,
            tag=ranking.tag,
            position=position,
            name=key.name,
            pitch=key.pitch.value,
        )
        for ranking in tags.rankings
        for position, key in enumerate(ranking.order)
    )
    session.flush()
    stats = load_stat_tags(session, deck)
    kept = prune_stats(stats, tags.role_tag_names)
    if kept != stats:
        save_stat_tags(session, deck, kept)


def _rewrite_rules(
    session: Session, deck: Deck, change: Callable[[Rule], Rule]
) -> None:
    for rule in list_rules(session, deck):
        changed = change(rule)
        if changed is not rule:
            save_rule(session, deck, changed)


def rename_role_tag(session: Session, deck: Deck, old: str, new: str) -> None:
    """Rename role tag ``old`` to ``new`` in the deck's tags, rankings and rules; flush.

    Cards' role tags, the ranking, the statistic entry (same position) and the
    tag swaps of every rule (any scope) change together. Nothing is written when the rename is refused.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``DeckTags.rename_role_tag`` refuses the names (unknown ``old``,
            ``new`` in use, invalid name).

    """
    tags = load_tags(session, deck)
    renamed = tags.rename_role_tag(old, new)
    if renamed == tags:
        return
    old, new = role_tag_name(old), role_tag_name(new)
    stats = load_stat_tags(session, deck)  # save_tags prunes the old name
    save_tags(session, deck, renamed)
    save_stat_tags(session, deck, rename_stat(stats, old, new))
    _rewrite_rules(session, deck, lambda r: rename_role_tag_in_rule(r, old, new))


def rename_opponent_tag(session: Session, deck: Deck, old: str, new: str) -> None:
    """Rename opponent tag ``old`` to ``new`` on the deck's heroes and rules; flush.

    Hero tags and the conditions of every general rule change together (a
    condition already listing ``new`` merges), and so do the matchups targeting
    the tag with their rules, pending choices and new card dismissals, and a
    condition listing that tag matchup. Nothing
    is written when the rename is refused.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            ``DeckTags.rename_opponent_tag`` refuses the names (unknown
            ``old``, ``new`` in use, blank name).

    """
    tags = load_tags(session, deck)
    deck_id = _deck_id(session, deck)
    rows = session.exec(select(MatchupRow).where(MatchupRow.deck_id == deck_id)).all()
    targeted = targeted_tags(row.hero_name for row in rows)
    renamed = tags.rename_opponent_tag(old, new, targeted)
    old, new = opponent_tag_name(old), opponent_tag_name(new)
    if old == new:
        return
    if renamed != tags:
        save_tags(session, deck, renamed)
    _rewrite_rules(session, deck, lambda r: rename_opponent_tag_in_rule(r, old, new))
    if old in targeted:
        was = Target(TargetKind.TAG, old).name
        now = Target(TargetKind.TAG, new).name
        for row in rows:
            if row.hero_name == was:
                row.hero_name = now
                session.add(row)
        pending.rename_hero(session, deck_id, was, now)
        new_cards.rename_hero(session, deck_id, was, now)
        touch_deck(deck)
        session.flush()


# --- Statistic tags -----------------------------------------------------------


def load_stat_tags(session: Session, deck: Deck) -> tuple[str, ...]:
    """Return the tags the deck prints match-deck statistics for, in order.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored value is invalid (``check_stat_tags``).

    """
    deck_id = _deck_id(session, deck)
    query = (
        select(StatTagRow)
        .where(StatTagRow.deck_id == deck_id)
        .order_by(col(StatTagRow.position))
    )
    return check_stat_tags([row.tag for row in session.exec(query)])


def save_stat_tags(session: Session, deck: Deck, tags: Sequence[str]) -> None:
    """Replace the deck's statistic list with ``tags``, in that order; flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet,
            ``check_stat_tags`` refuses the list, or a role entry is not a role
            tag in use in the deck.

    """
    deck_id = _deck_id(session, deck)
    checked = check_stat_tags(tags)
    roles = load_tags(session, deck).role_tag_names
    unknown = [tag for tag in checked if is_role_stat(tag) and tag not in roles]
    if unknown:
        msg = f"Statistic tags that are not role tags in use: {unknown}"
        raise ValueError(msg)
    session.exec(delete(StatTagRow).where(col(StatTagRow.deck_id) == deck_id))
    touch_deck(deck)
    session.add_all(
        StatTagRow(deck_id=deck_id, position=position, tag=tag)
        for position, tag in enumerate(checked)
    )
    session.flush()


# --- Rules --------------------------------------------------------------------


def _rule_ids(session: Session, deck_id: int) -> set[str]:
    query = select(RuleRow.id).where(RuleRow.deck_id == deck_id)
    return set(session.exec(query).all())


def _load_rule(row: RuleRow) -> Rule:
    rule = Rule.from_json(row.rule_json)
    if rule.id != row.id:
        msg = f"Stored rule {row.id!r} holds the JSON of rule {rule.id!r}"
        raise ValueError(msg)
    return rule


def save_rule(session: Session, deck: Deck, rule: Rule) -> None:
    """Store ``rule`` for the deck, replacing the stored rule with its id; flush.

    A replaced rule keeps its disabled-set and pair rows (the JSON is updated
    in place).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            a rule with that id is stored for another deck.

    """
    deck_id = _deck_id(session, deck)
    row = session.get(RuleRow, rule.id)
    if row is None:
        row = RuleRow(id=rule.id, deck_id=deck_id, rule_json=rule.to_json())
    elif row.deck_id != deck_id:
        msg = f"Rule {rule.id!r} belongs to another deck (deck {row.deck_id})"
        raise ValueError(msg)
    else:
        row.rule_json = rule.to_json()
    touch_deck(deck)
    session.add(row)
    session.flush()


def delete_rule(session: Session, deck: Deck, rule_id: str) -> None:
    """Delete the deck's rule ``rule_id``; flush.

    The database drops it from every matchup's disabled set and every
    acknowledged pair naming it (``ON DELETE CASCADE``).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            the connection does not enforce foreign keys.
        RuleNotFoundError: the deck has no rule with that id.

    """
    deck_id = _deck_id(session, deck)
    require_foreign_keys(session)
    row = session.get(RuleRow, rule_id)
    if row is None or row.deck_id != deck_id:
        msg = f"Deck {deck_id} has no rule {rule_id!r}"
        raise RuleNotFoundError(msg)
    touch_deck(deck)
    session.delete(row)
    session.flush()


def list_rules(session: Session, deck: Deck) -> tuple[Rule, ...]:
    """Return the deck's rules by ``rule_order`` (priority, then id).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored rule is invalid (``pydantic.ValidationError``) or its JSON
            names another id.

    """
    deck_id = _deck_id(session, deck)
    rows = session.exec(select(RuleRow).where(RuleRow.deck_id == deck_id)).all()
    return tuple(sorted((_load_rule(row) for row in rows), key=rule_order))


def reorder_rules(session: Session, deck: Deck, rule_ids: Sequence[str]) -> None:
    """Give the listed rules priorities ``0..n-1`` in that order; flush.

    ``rule_ids`` must hold every rule of one scope (all general rules, or all
    rules of one hero), each once, so no two rules of a scope share a priority
    by accident. An empty list does nothing.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, an
            id is repeated, the ids mix scopes or miss a rule of their scope.
        RuleNotFoundError: an id is not a rule of the deck.

    """
    by_id = {rule.id: rule for rule in list_rules(session, deck)}
    unknown = [rule_id for rule_id in rule_ids if rule_id not in by_id]
    if unknown:
        msg = f"Deck {_deck_id(session, deck)} has no rules {unknown}"
        raise RuleNotFoundError(msg)
    if len(set(rule_ids)) != len(rule_ids):
        msg = "A rule id is listed twice"
        raise ValueError(msg)
    if not rule_ids:
        return
    scope = by_id[rule_ids[0]].scope
    if any(by_id[rule_id].scope != scope for rule_id in rule_ids):
        msg = "The rules to reorder mix scopes"
        raise ValueError(msg)
    missing = sorted(r.id for r in by_id.values() if r.scope == scope)
    missing = [rule_id for rule_id in missing if rule_id not in rule_ids]
    if missing:
        msg = f"The list must hold every rule of the scope; missing {missing}"
        raise ValueError(msg)
    for priority, rule_id in enumerate(rule_ids):
        rule = by_id[rule_id]
        if rule.priority != priority:
            save_rule(session, deck, rule.replace(priority=priority))


def add_rule_last(session: Session, deck: Deck, rule: Rule) -> Rule:
    """Store ``rule`` after every other rule of its scope and return it; flush.

    Its priority is the highest of the scope plus one (0 when it has no other
    rule); the priority it comes with is ignored. At ``MAX_PRIORITY`` the scope
    is renumbered first (the other rules, ``0..n-1``).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            the rule's id is stored for another deck.

    """
    stored = session.get(RuleRow, rule.id)
    if stored is not None and stored.deck_id != _deck_id(session, deck):
        msg = f"Rule {rule.id!r} belongs to another deck (deck {stored.deck_id})"
        raise ValueError(msg)
    others = [
        r
        for r in list_rules(session, deck)
        if r.scope == rule.scope and r.id != rule.id
    ]
    if others and others[-1].priority >= MAX_PRIORITY:
        others = [r.replace(priority=i) for i, r in enumerate(others)]
        for renumbered in others:
            save_rule(session, deck, renumbered)
    last = rule.replace(priority=others[-1].priority + 1 if others else 0)
    save_rule(session, deck, last)
    return last


def add_rule_after(session: Session, deck: Deck, origin: str, copy: Rule) -> None:
    """Store the hero rule ``copy`` right after the rule ``origin`` of its hero; flush.

    The hero's rules are renumbered (``reorder_rules``); a general ``copy`` is
    only saved.

    Raises:
        ValueError: as ``save_rule``, or ``origin`` is no rule of the copy's hero.

    """
    save_rule(session, deck, copy)
    hero = copy.hero
    if hero is None:
        return
    order = [r.id for r in list_hero_rules(session, deck, hero) if r.id != copy.id]
    order.insert(order.index(origin) + 1, copy.id)
    reorder_rules(session, deck, order)


# --- Matchups -----------------------------------------------------------------


def _hero_rows(session: Session, deck_id: int, hero: CardKey) -> list[MatchupRow]:
    query = select(MatchupRow).where(
        MatchupRow.deck_id == deck_id, MatchupRow.hero_name == hero.name
    )
    return list(session.exec(query).all())


def _row_key(row: MatchupRow) -> PlanKey:
    return PlanKey(CardKey(row.hero_name), PlanKind(row.kind), row.variant_name)


def _matchup_row(session: Session, deck_id: int, key: PlanKey) -> MatchupRow | None:
    rows = _hero_rows(session, deck_id, key.hero)
    return next((row for row in rows if _row_key(row) == key), None)


def _found_row(session: Session, deck_id: int, key: PlanKey) -> MatchupRow:
    row = _matchup_row(session, deck_id, key)
    if row is None:
        msg = f"Deck {deck_id} has no matchup {str(key)!r}"
        raise MatchupNotFoundError(msg)
    return row


def _check_free(
    session: Session, deck_id: int, key: PlanKey, own: MatchupRow | None = None
) -> None:
    """Refuse a plan the deck already has (custom names ignoring case)."""
    for row in _hero_rows(session, deck_id, key.hero):
        if row is not own and _row_key(row).slot == key.slot:
            msg = f"Deck {deck_id} already has a matchup {str(_row_key(row))!r}"
            raise DuplicateMatchupError(msg)


def _check_disabled(session: Session, deck_id: int, matchup: Matchup) -> None:
    unknown = sorted(matchup.disabled_rule_ids - _rule_ids(session, deck_id))
    if unknown:
        msg = f"Disabled rules are not rules of deck {deck_id}: {unknown}"
        raise ValueError(msg)


def _write_matchup(
    session: Session, row: MatchupRow, matchup: Matchup, *, replace_sets: bool
) -> None:
    row.turn_order = matchup.turn_order
    row.note = matchup.note
    row.fat_deck = matchup.fat_deck
    row.fabrary_name = matchup.fabrary_name
    row.archived = matchup.archived
    session.add(row)
    session.flush()
    matchup_id = flushed_id(row)
    if replace_sets:
        for table in (DisabledRuleRow, AckFingerprintRow, ImportWarningRow):
            session.exec(delete(table).where(col(table.matchup_id) == matchup_id))
    session.add_all(
        DisabledRuleRow(matchup_id=matchup_id, rule_id=rule_id)
        for rule_id in sorted(matchup.disabled_rule_ids)
    )
    session.add_all(
        AckFingerprintRow(matchup_id=matchup_id, fingerprint=fingerprint)
        for fingerprint in sorted(matchup.acknowledged_fingerprints)
    )
    session.add_all(
        ImportWarningRow(matchup_id=matchup_id, position=position, message=message)
        for position, message in enumerate(matchup.import_warnings)
    )
    session.flush()


def create_matchup(session: Session, deck: Deck, matchup: Matchup) -> None:
    """Add ``matchup`` to the deck; flush. The hero's suggestion notice goes.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            a disabled rule id is not a rule of the deck.
        DuplicateMatchupError: the deck already has that plan.

    """
    deck_id = _deck_id(session, deck)
    _check_free(session, deck_id, matchup.key)
    _check_disabled(session, deck_id, matchup)
    row = MatchupRow(
        deck_id=deck_id,
        hero_name=matchup.hero.name,
        kind=matchup.kind,
        variant_name=matchup.variant_name,
    )
    touch_deck(deck)
    _write_matchup(session, row, matchup, replace_sets=False)
    delete_notices(session, deck, (NoticeKind.SUGGESTED,), matchup.hero)


def save_matchup(session: Session, deck: Deck, matchup: Matchup) -> None:
    """Replace the deck's stored matchup for ``matchup.key`` with it; flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            a disabled rule id is not a rule of the deck.
        MatchupNotFoundError: the deck has no such matchup.

    """
    deck_id = _deck_id(session, deck)
    row = _found_row(session, deck_id, matchup.key)
    _check_disabled(session, deck_id, matchup)
    touch_deck(deck)
    _write_matchup(session, row, matchup, replace_sets=True)


def _by_matchup[T](rows: Iterable[tuple[int, T]]) -> dict[int, list[T]]:
    found: dict[int, list[T]] = {}
    for matchup_id, value in rows:
        found.setdefault(matchup_id, []).append(value)
    return found


def _load_matchups(session: Session, rows: Sequence[MatchupRow]) -> list[Matchup]:
    """Return the matchups of ``rows``: three queries, however many rows."""
    ids = [flushed_id(row) for row in rows]
    if not ids:
        return []
    disabled = _by_matchup(
        session.exec(
            select(DisabledRuleRow.matchup_id, DisabledRuleRow.rule_id).where(
                col(DisabledRuleRow.matchup_id).in_(ids)
            )
        )
    )
    prints = _by_matchup(
        session.exec(
            select(AckFingerprintRow.matchup_id, AckFingerprintRow.fingerprint).where(
                col(AckFingerprintRow.matchup_id).in_(ids)
            )
        )
    )
    warnings = _by_matchup(
        session.exec(
            select(ImportWarningRow.matchup_id, ImportWarningRow.message)
            .where(col(ImportWarningRow.matchup_id).in_(ids))
            .order_by(col(ImportWarningRow.position))
        )
    )
    return [
        Matchup(
            hero=CardKey(row.hero_name),
            kind=PlanKind(row.kind),
            variant_name=row.variant_name,
            disabled_rule_ids=frozenset(disabled.get(matchup_id, ())),
            turn_order=row.turn_order,
            note=row.note,
            fat_deck=row.fat_deck,
            acknowledged_fingerprints=frozenset(prints.get(matchup_id, ())),
            fabrary_name=row.fabrary_name,
            archived=row.archived,
            import_warnings=tuple(warnings.get(matchup_id, ())),
        )
        for matchup_id, row in zip(ids, rows, strict=True)
    ]


def get_matchup(session: Session, deck: Deck, key: PlanKey) -> Matchup | None:
    """Return the deck's matchup ``key``, None when it has none.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored value is invalid (``pydantic.ValidationError``).

    """
    row = _matchup_row(session, _deck_id(session, deck), key)
    return None if row is None else _load_matchups(session, [row])[0]


def list_matchups(session: Session, deck: Deck) -> list[Matchup]:
    """Return the deck's matchups, sorted by plan (``PlanKey``).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored value is invalid (``pydantic.ValidationError``).

    """
    deck_id = _deck_id(session, deck)
    rows = session.exec(select(MatchupRow).where(MatchupRow.deck_id == deck_id)).all()
    return sorted(_load_matchups(session, rows), key=_by_plan)


def _by_plan(matchup: Matchup) -> PlanKey:
    return matchup.key


def list_hero_rules(session: Session, deck: Deck, hero: CardKey) -> list[Rule]:
    """Return the deck's rules scoped to ``hero``, in their order."""
    return sorted(
        (r for r in list_rules(session, deck) if r.hero == hero), key=rule_order
    )


def _disable(session: Session, row: MatchupRow, rule_ids: Iterable[str]) -> None:
    matchup_id = flushed_id(row)
    query = select(DisabledRuleRow.rule_id).where(
        DisabledRuleRow.matchup_id == matchup_id
    )
    have = set(session.exec(query).all())
    session.add_all(
        DisabledRuleRow(matchup_id=matchup_id, rule_id=rule_id)
        for rule_id in sorted(set(rule_ids) - have)
    )
    session.flush()


def add_hero_rule(session: Session, deck: Deck, rule: Rule, key: PlanKey) -> Rule:
    """Save the new hero rule ``rule`` for the plan ``key``; flush.

    It goes last in the hero's order and is switched off in every other plan of
    the hero (owner decision: a new rule is on for its plan only).

    Returns:
        The rule as saved.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, the
            rule is not scoped to ``key.hero`` or can't be added
            (``add_rule_last``).
        MatchupNotFoundError: the deck has no matchup ``key``.

    """
    deck_id = _deck_id(session, deck)
    _found_row(session, deck_id, key)
    if rule.hero != key.hero:
        msg = f"The rule is not a rule against {str(key.hero)!r}"
        raise ValueError(msg)
    saved = add_rule_last(session, deck, rule)
    for row in _hero_rows(session, deck_id, key.hero):
        if _row_key(row) != key:
            _disable(session, row, [saved.id])
    return saved


def rename_variant(session: Session, deck: Deck, key: PlanKey, name: str) -> PlanKey:
    """Rename the custom variant ``key``; flush. Its stored choices follow.

    Returns:
        The new key.

    Raises:
        ValueError: ``key`` is not a custom variant, ``name`` can't name one, or
            ``deck`` is not loaded in ``session`` or not saved yet.
        MatchupNotFoundError: the deck has no matchup ``key``.
        DuplicateMatchupError: the hero has a variant of that name.

    """
    deck_id = _deck_id(session, deck)
    if key.kind is not PlanKind.CUSTOM:
        msg = "Only a custom variant can be renamed"
        raise ValueError(msg)
    new = PlanKey(key.hero, key.kind, name.strip())
    row = _found_row(session, deck_id, key)
    if new == key:
        return key
    _check_free(session, deck_id, new, own=row)
    touch_deck(deck)
    row.variant_name = new.name
    session.add(row)
    new_cards.rename_dismissals(session, deck, key, new)
    pending.rename_choices(session, deck, key, new)
    session.flush()
    return new


def rules_deleted_with(session: Session, deck: Deck, key: PlanKey) -> list[Rule]:
    """Return the hero rules that deleting the plan ``key`` takes along.

    Every rule against the hero that no remaining plan of the hero has on; all
    of them for the hero's last plan.
    """
    left = [
        m for m in list_matchups(session, deck) if m.hero == key.hero and m.key != key
    ]
    return [
        rule
        for rule in list_hero_rules(session, deck, key.hero)
        if not any(m.is_enabled(rule) for m in left)
    ]


def delete_matchup(session: Session, deck: Deck, key: PlanKey) -> None:
    """Delete the deck's matchup ``key`` with its sets and rules; flush.

    The hero rules of ``rules_deleted_with`` go too, and with the hero's last
    plan its notices.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            the connection does not enforce foreign keys.
        MatchupNotFoundError: the deck has no matchup ``key``.

    """
    deck_id = _deck_id(session, deck)
    require_foreign_keys(session)
    row = _found_row(session, deck_id, key)
    doomed = rules_deleted_with(session, deck, key)
    touch_deck(deck)
    session.delete(row)
    session.flush()
    for rule in doomed:
        delete_rule(session, deck, rule.id)
    if not _hero_rows(session, deck_id, key.hero):
        delete_notices(session, deck, tuple(NoticeKind), key.hero)
    new_cards.delete_dismissals(session, deck, key)
    pending.delete_choices(session, deck, key)


def set_archived(
    session: Session, deck: Deck, hero: CardKey, *, archived: bool
) -> None:
    """Set the archived flag of every plan against ``hero``; flush.

    Unlike the other writers it does not stamp ``modified_at`` (a card data
    update archives and restores; ``repo.set_card_db_version`` is the same).

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.
        MatchupNotFoundError: the deck has no matchup against ``hero``.

    """
    deck_id = _deck_id(session, deck)
    rows = _hero_rows(session, deck_id, hero)
    if not rows:
        msg = f"Deck {deck_id} has no matchup against {str(hero)!r}"
        raise MatchupNotFoundError(msg)
    for row in rows:
        row.archived = archived
        session.add(row)
    session.flush()


# --- Matchup notices ----------------------------------------------------------


def add_notices(
    session: Session, deck: Deck, kind: NoticeKind, heroes: Iterable[CardKey]
) -> None:
    """Add a notice per hero (one already there is kept); flush, no ``modified_at``.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    deck_id = _deck_id(session, deck)
    have = {n.name for n in list_notices(session, deck, kind)}
    session.add_all(
        MatchupNoticeRow(deck_id=deck_id, kind=kind, hero_name=name)
        for name in sorted({hero.name for hero in heroes} - have)
    )
    session.flush()


def list_notices(
    session: Session, deck: Deck, kind: NoticeKind | None = None
) -> list[CardKey]:
    """Return the heroes of the deck's notices (of ``kind``, else all), sorted."""
    query = select(MatchupNoticeRow.hero_name).where(
        MatchupNoticeRow.deck_id == _deck_id(session, deck)
    )
    if kind is not None:
        query = query.where(MatchupNoticeRow.kind == kind)
    return sorted({CardKey(name) for name in session.exec(query).all()})


def delete_notices(
    session: Session,
    deck: Deck,
    kinds: Iterable[NoticeKind],
    hero: CardKey | None = None,
) -> None:
    """Delete the deck's notices of ``kinds`` (of ``hero`` only, if given); flush."""
    query = delete(MatchupNoticeRow).where(
        col(MatchupNoticeRow.deck_id) == _deck_id(session, deck),
        col(MatchupNoticeRow.kind).in_(list(kinds)),
    )
    if hero is not None:
        query = query.where(col(MatchupNoticeRow.hero_name) == hero.name)
    session.exec(query)
    session.flush()


# --- Stacking pair acknowledgments --------------------------------------------


def _pair_query(deck_id: int, pair: RulePair) -> ColumnElement[bool]:
    return and_(
        col(PairAckRow.deck_id) == deck_id,
        col(PairAckRow.first_rule_id) == pair.first,
        col(PairAckRow.second_rule_id) == pair.second,
    )


def load_pair_acks(session: Session, deck: Deck) -> frozenset[RulePair]:
    """Return the deck's acknowledged stacking pairs.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored pair is invalid (``pydantic.ValidationError``).

    """
    deck_id = _deck_id(session, deck)
    rows = session.exec(select(PairAckRow).where(PairAckRow.deck_id == deck_id))
    return frozenset(RulePair.of(r.first_rule_id, r.second_rule_id) for r in rows)


def acknowledge_pair(session: Session, deck: Deck, pair: RulePair) -> None:
    """Acknowledge the stacking of ``pair`` for the deck (no-op if done); flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            a rule of the pair is not a rule of the deck.

    """
    deck_id = _deck_id(session, deck)
    unknown = sorted({pair.first, pair.second} - _rule_ids(session, deck_id))
    if unknown:
        msg = f"The pair names rules that are not rules of deck {deck_id}: {unknown}"
        raise ValueError(msg)
    found = session.exec(select(PairAckRow).where(_pair_query(deck_id, pair)))
    if found.first() is not None:
        return
    touch_deck(deck)
    session.add(
        PairAckRow(
            deck_id=deck_id, first_rule_id=pair.first, second_rule_id=pair.second
        )
    )
    session.flush()


def withdraw_pair(session: Session, deck: Deck, pair: RulePair) -> None:
    """Withdraw the acknowledgment of ``pair`` (no-op if absent); flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet.

    """
    deck_id = _deck_id(session, deck)
    found = session.exec(select(PairAckRow).where(_pair_query(deck_id, pair)))
    if found.first() is None:
        return
    touch_deck(deck)
    session.exec(delete(PairAckRow).where(_pair_query(deck_id, pair)))
    session.flush()
