"""Sideboard plan repository: a deck's tags, rules, matchups and pair acks.

Same conventions as ``store/repo.py``: every function takes the ``Session``
first, flushes but never commits (the caller owns the transaction), and a
``deck`` argument must be loaded in that same session (``get_deck``), else
``ValueError`` before any change.

Values go in and come out as the domain values (``DeckTags``, ``Rule``,
``Matchup``, ``RulePair``); stored values are re-validated on load, so a bad
stored value raises the domain's validation error. Rules are stored as their
JSON (``Rule.to_json``); an edit updates that JSON in place, so the rule's
disabled-set and pair rows stay. Deleting a rule (``delete_rule``) or a deck
(``repo.delete_deck``) relies on the database's ``ON DELETE CASCADE`` and is
refused on a connection with foreign keys off.

Sets are replaced with a bulk ``DELETE`` before the new rows are added: the
unit of work inserts before it deletes, so a delete and re-add of the same
unique row in one flush would fail.

Every writer stamps the deck's ``modified_at`` (``repo.touch_deck``).
"""

from typing import TYPE_CHECKING

from sqlalchemy import and_, delete
from sqlmodel import col, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.matchup import Matchup
from fab_sideboard_companion.domain.rules import Rule, RulePair, rule_order
from fab_sideboard_companion.domain.tags import DeckTags, TagRanking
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
    MatchupRow,
    OpponentTagRow,
    PairAckRow,
    RankingRow,
    RoleTagRow,
    RuleRow,
)
from fab_sideboard_companion.store.repo import touch_deck

if TYPE_CHECKING:
    from sqlalchemy import ColumnElement
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck


class RuleNotFoundError(LookupError):
    """The deck has no rule with the given id."""


class MatchupNotFoundError(LookupError):
    """The deck has no matchup for the given hero."""


class DuplicateMatchupError(ValueError):
    """The deck already has a matchup for that hero (one per hero)."""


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

    Rankings are stored in their order.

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


# --- Matchups -----------------------------------------------------------------


def _matchup_row(session: Session, deck_id: int, hero: CardKey) -> MatchupRow | None:
    query = select(MatchupRow).where(
        MatchupRow.deck_id == deck_id, MatchupRow.hero_name == hero.name
    )
    return session.exec(query).one_or_none()


def _check_disabled(session: Session, deck_id: int, matchup: Matchup) -> None:
    unknown = sorted(matchup.disabled_rule_ids - _rule_ids(session, deck_id))
    if unknown:
        msg = f"Disabled rules are not rules of deck {deck_id}: {unknown}"
        raise ValueError(msg)


def _write_matchup(
    session: Session, row: MatchupRow, matchup: Matchup, *, replace_sets: bool
) -> None:
    row.turn_order = matchup.turn_order
    row.short_note = matchup.short_note
    row.full_note = matchup.full_note
    row.fat_deck = matchup.fat_deck
    row.fabrary_name = matchup.fabrary_name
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
    """Add ``matchup`` to the deck; flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            a disabled rule id is not a rule of the deck.
        DuplicateMatchupError: the deck already has a matchup for that hero.

    """
    deck_id = _deck_id(session, deck)
    if _matchup_row(session, deck_id, matchup.hero) is not None:
        msg = f"Deck {deck_id} already has a matchup against {matchup.hero.name!r}"
        raise DuplicateMatchupError(msg)
    _check_disabled(session, deck_id, matchup)
    row = MatchupRow(deck_id=deck_id, hero_name=matchup.hero.name)
    touch_deck(deck)
    _write_matchup(session, row, matchup, replace_sets=False)


def save_matchup(session: Session, deck: Deck, matchup: Matchup) -> None:
    """Replace the deck's stored matchup for ``matchup.hero`` with it; flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            a disabled rule id is not a rule of the deck.
        MatchupNotFoundError: the deck has no matchup for that hero.

    """
    deck_id = _deck_id(session, deck)
    row = _matchup_row(session, deck_id, matchup.hero)
    if row is None:
        msg = f"Deck {deck_id} has no matchup against {matchup.hero.name!r}"
        raise MatchupNotFoundError(msg)
    _check_disabled(session, deck_id, matchup)
    touch_deck(deck)
    _write_matchup(session, row, matchup, replace_sets=True)


def _load_matchup(session: Session, row: MatchupRow) -> Matchup:
    matchup_id = flushed_id(row)
    disabled = session.exec(
        select(DisabledRuleRow.rule_id).where(DisabledRuleRow.matchup_id == matchup_id)
    ).all()
    prints = session.exec(
        select(AckFingerprintRow.fingerprint).where(
            AckFingerprintRow.matchup_id == matchup_id
        )
    ).all()
    warnings = session.exec(
        select(ImportWarningRow.message)
        .where(ImportWarningRow.matchup_id == matchup_id)
        .order_by(col(ImportWarningRow.position))
    ).all()
    return Matchup(
        hero=CardKey(row.hero_name),
        disabled_rule_ids=frozenset(disabled),
        turn_order=row.turn_order,
        short_note=row.short_note,
        full_note=row.full_note,
        fat_deck=row.fat_deck,
        acknowledged_fingerprints=frozenset(prints),
        fabrary_name=row.fabrary_name,
        import_warnings=tuple(warnings),
    )


def get_matchup(session: Session, deck: Deck, hero: CardKey) -> Matchup | None:
    """Return the deck's matchup against ``hero``, None when it has none.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored value is invalid (``pydantic.ValidationError``).

    """
    row = _matchup_row(session, _deck_id(session, deck), hero)
    return None if row is None else _load_matchup(session, row)


def list_matchups(session: Session, deck: Deck) -> list[Matchup]:
    """Return the deck's matchups, sorted by hero.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or a
            stored value is invalid (``pydantic.ValidationError``).

    """
    deck_id = _deck_id(session, deck)
    rows = session.exec(select(MatchupRow).where(MatchupRow.deck_id == deck_id))
    return sorted((_load_matchup(session, row) for row in rows), key=_by_hero)


def _by_hero(matchup: Matchup) -> CardKey:
    return matchup.hero


def delete_matchup(session: Session, deck: Deck, hero: CardKey) -> None:
    """Delete the deck's matchup against ``hero`` with its sets; flush.

    Raises:
        ValueError: ``deck`` is not loaded in ``session`` or not saved yet, or
            the connection does not enforce foreign keys.
        MatchupNotFoundError: the deck has no matchup for that hero.

    """
    deck_id = _deck_id(session, deck)
    require_foreign_keys(session)
    row = _matchup_row(session, deck_id, hero)
    if row is None:
        msg = f"Deck {deck_id} has no matchup against {hero.name!r}"
        raise MatchupNotFoundError(msg)
    touch_deck(deck)
    session.delete(row)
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
