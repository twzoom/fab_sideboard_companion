"""Tests for archiving, restoring and suggesting matchups after a card update."""

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase, CardDataMissingError
from fab_sideboard_companion.changes.card_update import (
    CardUpdateSummary,
    FlaggedDeck,
    _merge,
    apply_card_data,
    pending_summary,
    summary_lines,
)
from fab_sideboard_companion.changes.matchup_lifecycle import (
    NotSuggestedError,
    archive_illegal,
    archive_suggestions,
    create_matchups,
    create_target,
    create_variant,
    missing_living_legends,
    offered_targets,
    skip_suggestion,
)
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    Format,
    MatchupStatus,
    NoticeKind,
    Pitch,
    PlanKind,
)
from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
from fab_sideboard_companion.domain.tags import GO_FIRST
from fab_sideboard_companion.store import plans, repo, resolution
from tests.factories import (
    cc_legal_heroes,
    clean_decklist,
    make_card,
    sage_card_db,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from sqlmodel import Session

    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.store.models import Deck

TODAY = dt.date(2026, 11, 20)
AURORA = CardKey("Aurora, Shooting Star")
NEW_A = CardKey("Newcomer A")
NEW_B = CardKey("Newcomer B")
FUTURE = CardKey("Future Hero")


def hero(key: CardKey, **fields: object) -> Card:
    return make_card(key.name, Pitch.WHITE, types=frozenset({"hero"}), **fields)


def versioned(
    db: CardDatabase,
    version: str,
    *,
    aurora: Mapping[str, object] | None = None,
    add: Iterable[Card] = (),
) -> CardDatabase:
    cards = {card.key: card for card in db}
    if aurora is not None:
        cards[AURORA] = cards[AURORA].model_copy(update=aurora)
    cards |= {card.key: card for card in add}
    return CardDatabase(cards, version=version)


@pytest.fixture
def v1(card_db: CardDatabase) -> CardDatabase:
    return versioned(cc_legal_heroes(sage_card_db(card_db), AURORA.name), "v1")


def apply(session: Session, new: CardDatabase, *known: CardDatabase) -> None:
    versions = {db.version: db for db in known}

    def load_old(version: str) -> CardDatabase:
        if version not in versions:
            raise CardDataMissingError(version)
        return versions[version]

    apply_card_data(session, new, load_old=load_old, today=TODAY)


def saved(
    session: Session, cards: CardDatabase, *heroes: CardKey, auto: bool = True
) -> Deck:
    """Save a deck with a matchup per hero; ``auto`` sets the auto-archive setting."""
    repo.set_auto_archive(session, on=auto)
    deck = repo.create_deck(
        session,
        name="Dash",
        deck_format=Format.CC,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    for key in heroes:
        plans.create_matchup(session, deck, Matchup(hero=key, note="Keep"))
    session.commit()
    return deck


def test_create_selected_new_heroes(session: Session, v1: CardDatabase) -> None:
    deck = saved(session, v1)
    v2 = versioned(
        v1,
        "v2",
        add=(
            hero(NEW_A),
            hero(NEW_B),
            hero(FUTURE, release_date=None),
        ),
    )
    apply(session, v2, v1)
    suggested = plans.list_notices(session, deck, NoticeKind.SUGGESTED)
    assert suggested == [NEW_A, NEW_B]  # the unreleased hero is not offered
    created = create_matchups(session, deck, [NEW_A], v2)
    assert created == (NEW_A,)
    assert [m.hero for m in plans.list_matchups(session, deck)] == [NEW_A]
    # Only the created hero's suggestion goes; the rest stays until skipped.
    assert plans.list_notices(session, deck, NoticeKind.SUGGESTED) == [NEW_B]
    open_heroes = {c.key for c in resolution.not_started(session, deck_id(deck), v2)}
    assert NEW_B in open_heroes  # skipped: still Not started
    assert create_matchups(session, deck, [NEW_A], v2) == ()  # got one since
    with pytest.raises(ValueError, match="not a hero legal"):
        create_matchups(session, deck, [CardKey("Nobody")], v2)


def test_skip_clears_only_that_deck(session: Session, v1: CardDatabase) -> None:
    first = saved(session, v1)
    second = saved(session, v1)
    apply(session, versioned(v1, "v2", add=(hero(NEW_A),)), v1)
    apply(session, versioned(v1, "v2", add=(hero(NEW_A),)), v1)  # idempotent
    skip_suggestion(session, first)
    assert plans.list_notices(session, first) == []
    assert plans.list_notices(session, second) == [NEW_A]


BANNED: dict[str, object] = {"banned": {Format.CC: True}}


def test_update_suggests(session: Session, v1: CardDatabase) -> None:
    deck = saved(session, v1, AURORA, auto=False)
    v2 = versioned(v1, "v2", aurora=BANNED)
    apply(session, v2, v1)
    matchup = plans.get_matchup(session, deck, PlanKey(AURORA))
    assert matchup is not None
    assert not matchup.archived
    assert plans.list_notices(session, deck, NoticeKind.ARCHIVED) == []
    [found] = archive_suggestions(session, deck, v2)
    assert (found.hero, found.plans) == (AURORA, (PlanKey(AURORA),))
    assert found.reason
    assert archive_suggestions(session, deck, v1) == ()


def test_archive_illegal_archives_what_is_suggested(
    session: Session, v1: CardDatabase
) -> None:
    deck = saved(session, v1, AURORA, NEW_A, auto=False)
    v2 = versioned(v1, "v2", aurora=BANNED)
    with pytest.raises(NotSuggestedError):
        archive_illegal(session, deck, [AURORA, NEW_A], v2)
    assert not any(m.archived for m in plans.list_matchups(session, deck))
    assert archive_illegal(session, deck, [AURORA], v2) == (AURORA,)
    matchup = plans.get_matchup(session, deck, PlanKey(AURORA))
    assert matchup is not None
    assert matchup.archived
    assert plans.list_notices(session, deck, NoticeKind.ARCHIVED) == [AURORA]
    assert archive_suggestions(session, deck, v2) == ()


def test_restore_ignores_the_setting(session: Session, v1: CardDatabase) -> None:
    deck = saved(session, v1, AURORA, auto=False)
    v2 = versioned(v1, "v2", aurora=BANNED)
    apply(session, v2, v1)
    archive_illegal(session, deck, [AURORA], v2)
    session.commit()
    apply(session, versioned(v1, "v3"), v1, v2)  # legal again
    matchup = plans.get_matchup(session, deck, PlanKey(AURORA))
    assert matchup is not None
    assert not matchup.archived
    assert plans.list_notices(session, deck, NoticeKind.RESTORED) == [AURORA]


def test_update_archives_when_set(session: Session, v1: CardDatabase) -> None:
    deck = saved(session, v1, AURORA)
    apply(session, versioned(v1, "v2", aurora=BANNED), v1)
    matchup = plans.get_matchup(session, deck, PlanKey(AURORA))
    assert matchup is not None
    assert matchup.archived


def test_archive_then_restore_with_notice(session: Session, v1: CardDatabase) -> None:
    deck = saved(session, v1, AURORA)
    stamp = deck.modified_at
    legend: dict[str, object] = {"legality": {Format.CC: False}, "living_legend": True}
    v2 = versioned(v1, "v2", aurora=legend)
    apply(session, v2, v1)
    matchup = plans.get_matchup(session, deck, PlanKey(AURORA))
    assert matchup is not None
    assert matchup.archived
    assert matchup.note == "Keep"  # never deleted
    assert plans.list_notices(session, deck, NoticeKind.ARCHIVED) == [AURORA]
    assert deck.modified_at == stamp
    result = resolution.resolve_matchup(
        session, deck_id(deck), PlanKey(AURORA), v2, today=TODAY
    )
    assert result.status is MatchupStatus.ARCHIVED
    summary = pending_summary(session)
    assert summary is not None
    assert summary.has_lifecycle
    assert any(
        "Archived" in line and AURORA.name in line for line in summary_lines(summary)
    )

    apply(session, versioned(v1, "v3"), v1, v2)  # legal again
    matchup = plans.get_matchup(session, deck, PlanKey(AURORA))
    assert matchup is not None
    assert not matchup.archived
    assert plans.list_notices(session, deck, NoticeKind.ARCHIVED) == []
    assert plans.list_notices(session, deck, NoticeKind.RESTORED) == [AURORA]
    merged = pending_summary(session)
    assert merged is not None
    assert not any(d.archived for d in (*merged.flagged, *merged.unflagged_decks))


def test_banned_hero_archives_without_not_ready(
    session: Session, v1: CardDatabase
) -> None:
    deck = saved(session, v1, AURORA)
    apply(session, versioned(v1, "v2", aurora={"banned": {Format.CC: True}}), v1)
    matchup = plans.get_matchup(session, deck, PlanKey(AURORA))
    assert matchup is not None
    assert matchup.archived
    summary = pending_summary(session)
    assert summary is not None
    assert all(not d.not_ready for d in summary.flagged)


def deck_id(deck: Deck) -> int:
    assert deck.id is not None
    return deck.id


def test_sage_benched_hero_archives_and_second_run_is_quiet(
    session: Session, v1: CardDatabase
) -> None:
    deck = saved(session, v1, AURORA)
    benched = versioned(v1, "v2", aurora={"banned": {Format.CC: True}})
    apply(session, benched, v1)
    notice = plans.list_notices(session, deck, NoticeKind.ARCHIVED)
    apply(session, benched, v1)  # nothing to move: no second archive, no new notice
    assert plans.list_notices(session, deck, NoticeKind.ARCHIVED) == notice == [AURORA]
    summary = pending_summary(session)
    assert summary is not None
    assert sum(AURORA.name in d.archived for d in summary.unflagged_decks) == 1


def test_archive_only_summary_is_never_quiet(
    session: Session, v1: CardDatabase
) -> None:
    saved(session, v1, AURORA)
    apply(session, versioned(v1, "v2", aurora={"banned": {Format.CC: True}}), v1)
    summary = pending_summary(session)
    assert summary is not None
    assert summary.flagged == ()  # Ready before, archived now: not "no longer Ready"
    assert summary.has_lifecycle


def test_old_summary_json_without_lifecycle_reads() -> None:
    old = (
        '{"from_version":"v1","to_version":"v2","cards":null,"moved":[1],'
        '"flagged":[{"deck_id":1,"name":"D","flags":[],"not_ready":[],"reason":null}],'
        '"unflagged_decks":[{"deck_id":2,"name":"E"}]}'
    )
    summary = CardUpdateSummary.model_validate_json(old)
    assert not summary.has_lifecycle
    assert summary.flagged[0].archived == ()


def test_merge_cancels_archive_then_restore_for_flagged_decks() -> None:
    base = CardUpdateSummary(from_version="v1", to_version="v2", cards=None)
    archived = FlaggedDeck(deck_id=1, name="D", archived=("Hero",))
    restored = FlaggedDeck(deck_id=1, name="D", restored=("Hero",))
    (merged,) = _merge(
        base.model_copy(update={"flagged": (archived,)}),
        base.model_copy(update={"flagged": (restored,)}),
    ).flagged
    assert merged.archived == ()
    assert merged.restored == ()


def test_archive_all_plans(session: Session, v1: CardDatabase) -> None:
    deck = saved(session, v1, AURORA)
    plans.create_matchup(session, deck, Matchup(hero=AURORA, kind=PlanKind.FIRST))
    session.commit()
    banned = versioned(v1, "v2", aurora={"banned": {Format.CC: True}})
    apply(session, banned, v1)
    assert [m.archived for m in plans.list_matchups(session, deck)] == [True, True]
    # A new live plan beside archived ones: the next update makes all agree.
    plans.create_matchup(session, deck, Matchup(hero=AURORA, kind=PlanKind.SECOND))
    session.commit()
    back = versioned(v1, "v3")
    apply(session, back, v1, banned)
    assert [m.archived for m in plans.list_matchups(session, deck)] == [False] * 3


def test_hero_with_only_variants_is_started(session: Session, v1: CardDatabase) -> None:
    deck = saved(session, v1)
    create_variant(session, deck, PlanKey(AURORA, PlanKind.FIRST), (), v1)
    session.commit()
    assert deck.id is not None
    assert AURORA not in {c.key for c in resolution.not_started(session, deck.id, v1)}
    assert create_matchups(session, deck, [AURORA], v1) == ()
    with pytest.raises(ValueError, match="legal"):
        create_variant(session, deck, PlanKey(NEW_A), (), v1)
    with pytest.raises(ValueError, match="Not rules"):
        create_variant(session, deck, PlanKey(AURORA), ("nope",), v1)


WIZARD = CardKey("@class:wizard")
AGGRO = CardKey("@tag:aggro")


def test_covered_heroes_leave_not_started_and_the_banner(
    session: Session, v1: CardDatabase
) -> None:
    mage = hero(NEW_A, classes=frozenset({"wizard"}))
    iced = hero(NEW_B, essence=frozenset({"wizard"}))
    v2 = versioned(v1, "v2", add=(mage, iced))
    deck = saved(session, v1)
    apply(session, v2, v1)
    assert plans.list_notices(session, deck, NoticeKind.SUGGESTED) == [NEW_A, NEW_B]
    tags = plans.load_tags(session, deck).add_opponent_tag(AURORA, "aggro")
    plans.save_tags(session, deck, tags)
    create_target(session, deck, WIZARD, v2)
    create_target(session, deck, AGGRO, v2)

    open_heroes = {c.key for c in resolution.not_started(session, deck_id(deck), v2)}
    assert not open_heroes & {AURORA, NEW_A, NEW_B}
    found = {c.key: by for c, by in resolution.covered(session, deck_id(deck), v2)}
    assert [t.label for t in found[NEW_B]] == ["Wizard (class)"]
    assert [t.label for t in found[AURORA]] == ["aggro (tag)"]
    # A covered hero can still get its own matchup, and leaves the list.
    assert create_matchups(session, deck, [NEW_A], v2) == (NEW_A,)
    assert NEW_A not in {
        c.key for c, _ in resolution.covered(session, deck_id(deck), v2)
    }


def test_new_covered_hero_is_not_suggested(session: Session, v1: CardDatabase) -> None:
    mage = hero(NEW_A, classes=frozenset({"wizard"}))
    deck = saved(session, v1)
    first = versioned(v1, "v2", add=(mage,))
    apply(session, first, v1)
    create_target(session, deck, WIZARD, first)
    other = hero(NEW_B, classes=frozenset({"wizard"}))
    apply(session, versioned(first, "v3", add=(other,)), v1, first)
    assert NEW_B not in plans.list_notices(session, deck, NoticeKind.SUGGESTED)


def test_create_target_checks_and_variants(session: Session, v1: CardDatabase) -> None:
    cards = versioned(v1, "v1", add=(hero(NEW_A, classes=frozenset({"wizard"})),))
    deck = saved(session, cards)
    for bad in (CardKey("@class:ranger"), CardKey("@tag:nobody"), NEW_A):
        with pytest.raises(ValueError, match="not a class, talent or opponent tag"):
            create_target(session, deck, bad, cards)
    tags = plans.load_tags(session, deck).add_opponent_tag(AURORA, GO_FIRST)
    plans.save_tags(session, deck, tags)
    assert GO_FIRST not in {t.value for t in offered_targets(session, deck, cards)}
    with pytest.raises(ValueError, match="not a hero legal"):
        create_variant(session, deck, PlanKey(WIZARD, PlanKind.FIRST), [], cards)
    create_target(session, deck, WIZARD, cards)
    with pytest.raises(plans.DuplicateMatchupError):
        create_target(session, deck, WIZARD, cards)
    create_variant(session, deck, PlanKey(WIZARD, PlanKind.FIRST), [], cards)
    assert [str(m.key) for m in plans.list_matchups(session, deck)] == [
        "Wizard (class)",
        "Wizard (class) — Going first",
    ]


def test_card_update_never_archives_a_target(
    session: Session, v1: CardDatabase
) -> None:
    deck = saved(session, v1, WIZARD)
    apply(session, versioned(v1, "v2", aurora={"banned": {Format.CC: True}}), v1)
    matchup = plans.get_matchup(session, deck, PlanKey(WIZARD))
    assert matchup is not None
    assert not matchup.archived
    assert plans.list_notices(session, deck, NoticeKind.ARCHIVED) == []


def _ll_cards(v1: CardDatabase) -> tuple[CardDatabase, dict[str, CardKey]]:
    """Return ``v1`` without Living Legends, plus one hero per case (LL legal)."""
    legal = {Format.LL: True}
    heroes = {
        "plain": hero(CardKey("Legend Plain"), living_legend=True, legality=legal),
        "archived": hero(
            CardKey("Legend Archived"), living_legend=True, legality=legal
        ),
        "class": hero(
            CardKey("Legend Wizard"),
            living_legend=True,
            legality=legal,
            classes=frozenset({"wizard"}),
        ),
        "tag": hero(CardKey("Legend Tagged"), living_legend=True, legality=legal),
        "not_legal": hero(CardKey("Legend Retired"), living_legend=True),
        "young": hero(CardKey("Plain Adult"), legality=legal),
    }
    stripped = [card.model_copy(update={"living_legend": False}) for card in v1]
    db = CardDatabase({card.key: card for card in stripped}, version="v1")
    return versioned(db, "v1", add=heroes.values()), {
        case: card.key for case, card in heroes.items()
    }


def test_missing_living_legends(session: Session, v1: CardDatabase) -> None:
    cards, keys = _ll_cards(v1)
    deck = repo.create_deck(
        session,
        name="Legends",
        deck_format=Format.LL,
        decklist=clean_decklist(cards),
        card_db_version="v1",
    )
    plans.create_matchup(session, deck, Matchup(hero=keys["archived"]))
    plans.set_archived(session, deck, keys["archived"], archived=True)
    plans.create_matchup(session, deck, Matchup(hero=WIZARD))
    plans.create_matchup(session, deck, Matchup(hero=CardKey("@tag:Slow")))
    tags = plans.load_tags(session, deck).add_opponent_tag(keys["tag"], "Slow")
    plans.save_tags(session, deck, tags)
    assert missing_living_legends(session, deck, cards) == (keys["plain"],)
    create_matchups(session, deck, [keys["plain"]], cards)
    assert missing_living_legends(session, deck, cards) == ()


def test_no_missing_living_legends_outside_living_legend(
    session: Session, v1: CardDatabase
) -> None:
    cards, _ = _ll_cards(v1)
    deck = saved(session, cards)  # a CC deck
    assert missing_living_legends(session, deck, cards) == ()
