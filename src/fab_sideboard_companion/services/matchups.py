"""Services: matchups."""

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from fab_sideboard_companion.cards.database import (
    UnknownCardError,
)
from fab_sideboard_companion.changes import matchup_lifecycle
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckListError
from fab_sideboard_companion.domain.enums import FlagLevel, Format, NoticeKind
from fab_sideboard_companion.domain.rules import RulePair
from fab_sideboard_companion.domain.targets import TargetKind, parse_target
from fab_sideboard_companion.engine.deck_resolution import LoadoutChoiceNeededError
from fab_sideboard_companion.engine.matching import target_covers
from fab_sideboard_companion.engine.stacking import STACKING
from fab_sideboard_companion.formats.rules import rules_for
from fab_sideboard_companion.services import core
from fab_sideboard_companion.services.core import _cards, _session, _write_session
from fab_sideboard_companion.services.importing import deck_format
from fab_sideboard_companion.services.pdf_export import _hero_namer
from fab_sideboard_companion.services.plan_editor import (
    archive_rows,
    editor_view,
    heroes_to_pick,
)
from fab_sideboard_companion.services.rules import _deck_rule
from fab_sideboard_companion.services.views import matchup_views
from fab_sideboard_companion.services.views.models import format_title
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.resolution import (
    covered,
    not_started,
    resolve_all,
    resolve_matchup,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from sqlmodel import Session

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card
    from fab_sideboard_companion.domain.enums import (
        TurnOrder,
    )
    from fab_sideboard_companion.domain.hero_names import HeroNamer
    from fab_sideboard_companion.domain.matchup import Matchup, PlanKey
    from fab_sideboard_companion.domain.tags import DeckTags
    from fab_sideboard_companion.domain.targets import Target
    from fab_sideboard_companion.engine.deck_resolution import MatchupResult
    from fab_sideboard_companion.store.models import Deck


# --- Matchups -----------------------------------------------------------------


def _found(session: Session, deck: Deck, plan: PlanKey) -> Matchup:
    matchup = plans.get_matchup(session, deck, plan)
    if matchup is None:
        msg = f"Deck {deck.id} has no matchup {plan}"
        raise plans.MatchupNotFoundError(msg)
    return matchup


def _hero_plans(session: Session, deck: Deck, hero: CardKey) -> list[Matchup]:
    return [m for m in plans.list_matchups(session, deck) if m.hero == hero]


@dataclass(frozen=True)
class MatchupDeleteImpact:
    """What deleting a matchup takes along besides the matchup itself."""

    hero_rules: int
    """Rules of the hero deleted with it: those no remaining plan has on."""
    pairs: int
    """Acknowledged stacking pairs that name one of those rules."""
    unreleased: bool = False
    """The hero is not released yet: it goes back to Unreleased, not Not started."""
    last: bool = True
    """It is the hero's only plan."""


def set_turn_order_default(deck_id: int, order: TurnOrder) -> None:
    """Save the deck's turn-order default.

    Raises:
        DeckNotFoundError: the deck was deleted.

    """
    with _write_session() as session:
        repo.set_turn_order_default(session, repo.get_deck(session, deck_id), order)
        session.commit()


def variant_options(deck_id: int, hero: str) -> matchup_views.VariantOptions:
    """Return what a new plan against ``hero`` can be.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    key = CardKey(hero)
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        return matchup_views.variant_options(
            _hero_namer(session, deck.format, cards).label(hero),
            _hero_plans(session, deck, key),
            plans.list_hero_rules(session, deck, key),
            plans.load_tags(session, deck).role_tag_names,
        )


def create_variant(deck_id: int, plan: PlanKey, use_rules: Collection[str]) -> None:
    """Create the plan ``plan`` with ``use_rules`` of the hero's rules switched on.

    Raises:
        ValueError: the deck has that plan, the hero is not legal in its format
            or a rule is not a rule against it.
        DeckNotFoundError: the deck was deleted.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        matchup_lifecycle.create_variant(session, deck, plan, use_rules, _cards())
        session.commit()


def rename_variant(deck_id: int, plan: PlanKey, name: str) -> PlanKey:
    """Rename the custom variant ``plan``; return its new key.

    Raises:
        ValueError: ``name`` can't name a variant, or the hero has one of it.
        DeckNotFoundError: the deck was deleted.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        new = plans.rename_variant(session, deck, plan, name)
        session.commit()
    return new


def _edit_matchup(deck_id: int, plan: PlanKey, **changes: object) -> None:
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        matchup = _found(session, deck, plan)
        plans.save_matchup(session, deck, matchup.replace(**changes))
        session.commit()


def set_matchup_turn_order(
    deck_id: int, plan: PlanKey, order: TurnOrder | None
) -> None:
    """Save the matchup's turn order (``None``: the deck default applies).

    Raises:
        ValueError: a built-in variant, which has no turn order of its own.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    _edit_matchup(deck_id, plan, turn_order=order)


def set_note(deck_id: int, plan: PlanKey, text: str) -> None:
    """Save the note exactly as typed.

    Raises:
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    _edit_matchup(deck_id, plan, note=text)


def set_fat_deck(deck_id: int, plan: PlanKey, *, fat: bool) -> None:
    """Save the fat-deck marker.

    Raises:
        ValueError: ``fat`` on a Silver Age deck.
        DeckNotFoundError: the deck was deleted.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    if fat and not rules_for(deck_format(deck_id)).allows_fat_deck:
        msg = "Silver Age has no fat-deck matchups."
        raise ValueError(msg)
    _edit_matchup(deck_id, plan, fat_deck=fat)


def _change_set(
    deck_id: int,
    plan: PlanKey,
    field: str,
    change: Callable[[frozenset[str]], frozenset[str]],
    rule_id: str | None = None,
) -> None:
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        if rule_id is not None:
            _deck_rule(session, deck, rule_id)
        matchup = _found(session, deck, plan)
        current: frozenset[str] = getattr(matchup, field)
        plans.save_matchup(session, deck, matchup.replace(**{field: change(current)}))
        session.commit()


def set_rule_enabled(
    deck_id: int, plan: PlanKey, rule_id: str, *, enabled: bool
) -> None:
    """Switch a rule on or off in the matchup.

    Raises:
        RuleNotFoundError: the deck has no such rule.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    _change_set(
        deck_id,
        plan,
        "disabled_rule_ids",
        lambda s: s - {rule_id} if enabled else s | {rule_id},
        rule_id,
    )


def acknowledge(deck_id: int, plan: PlanKey, fingerprint: str) -> None:
    """Acknowledge the warning with ``fingerprint`` in the matchup (idempotent).

    Raises:
        ValueError: ``fingerprint`` is malformed.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    _change_set(deck_id, plan, "acknowledged_fingerprints", lambda s: s | {fingerprint})


def acknowledge_everywhere(deck_id: int, code: str) -> list[PlanKey]:
    """Acknowledge the open warnings with ``code`` in every live matchup.

    The card and counts don't matter. Archived matchups and errors are left as
    they are; matchups made later are not affected. Nothing changes while the
    matchups can't be resolved (``matchups_tab`` says why).

    Returns:
        The plans that changed.

    Raises:
        ValueError: ``code`` is the stacking warning, acknowledged per rule pair.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    if code == STACKING:
        msg = "Stacking warnings are acknowledged per pair of rules."
        raise ValueError(msg)
    cards = _cards()
    changed: list[PlanKey] = []
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        try:
            results = resolve_all(session, deck_id, cards, today=core.today())
        except (
            LoadoutChoiceNeededError,
            DeckListError,
            UnknownCardError,
            repo.NoDeckVersionError,
        ):
            return []
        for result in results:
            matchup = result.matchup
            prints = frozenset(
                flag.fingerprint
                for flag in result.open_flags
                if flag.level is FlagLevel.WARNING and flag.code == code
            )
            if matchup.archived or not prints:
                continue
            acked = matchup.acknowledged_fingerprints | prints
            plans.save_matchup(
                session, deck, matchup.replace(acknowledged_fingerprints=acked)
            )
            changed.append(matchup.key)
        session.commit()
    return changed


def withdraw_acknowledgment(deck_id: int, plan: PlanKey, fingerprint: str) -> None:
    """Withdraw an acknowledgment from the matchup (idempotent).

    Raises:
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    _change_set(deck_id, plan, "acknowledged_fingerprints", lambda s: s - {fingerprint})


def acknowledge_pair(deck_id: int, first_rule_id: str, second_rule_id: str) -> None:
    """Acknowledge the stacking of two rules, deck-wide.

    Raises:
        ValueError: a rule id is not a rule of the deck, or both are equal.

    """
    pair = RulePair.of(first_rule_id, second_rule_id)
    with _write_session() as session:
        plans.acknowledge_pair(session, repo.get_deck(session, deck_id), pair)
        session.commit()


def withdraw_pair(deck_id: int, first_rule_id: str, second_rule_id: str) -> None:
    """Withdraw the acknowledgment of a stacking pair (no-op if absent)."""
    pair = RulePair.of(first_rule_id, second_rule_id)
    with _write_session() as session:
        plans.withdraw_pair(session, repo.get_deck(session, deck_id), pair)
        session.commit()


def matchup_delete_impact(deck_id: int, plan: PlanKey) -> MatchupDeleteImpact:
    """Return how many hero rules and acknowledged pairs go with the matchup.

    ``unreleased`` is ``False`` for a hero gone from the card data.

    Raises:
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        _found(session, deck, plan)
        ids = {r.id for r in plans.rules_deleted_with(session, deck, plan)}
        pairs = [
            p for p in plans.load_pair_acks(session, deck) if {p.first, p.second} & ids
        ]
        last = len(_hero_plans(session, deck, plan.hero)) == 1
    cards = _cards()
    unreleased = plan.hero in cards and not cards.get(plan.hero).released_by(
        core.today()
    )
    return MatchupDeleteImpact(len(ids), len(pairs), unreleased, last)


def delete_matchup(deck_id: int, plan: PlanKey) -> None:
    """Delete the matchup and the hero rules no remaining plan has on.

    Raises:
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    with _write_session() as session:
        plans.delete_matchup(session, repo.get_deck(session, deck_id), plan)
        session.commit()


def matchups_tab(deck_id: int) -> matchup_views.MatchupsTabView | None:
    """Return the Matchups tab: rows, counts and the heroes without a matchup.

    Those are split into ``not_started`` (released by ``today()``) and
    ``unreleased``, which is empty when ``show_unreleased`` is off.

    A default loadout that needs a choice gives a view with a ``message`` and
    no rows. ``None`` when the decklist can't be read
    (like ``tags_view``). Resolves every matchup on every call.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        default = deck.turn_order_default
        try:
            results = resolve_all(session, deck_id, cards, today=core.today())
        except LoadoutChoiceNeededError:
            return matchup_views.MatchupsTabView(message=matchup_views.CHOICE_MESSAGE)
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        namer = _hero_namer(session, deck.format, cards)
        tags = plans.load_tags(session, deck)
        heroes = cards.heroes(deck.format)
        rows = tuple(
            sorted(
                (
                    replace(
                        _row(result, default, namer, heroes, tags),
                        traits=_traits(cards, result.matchup.hero),
                    )
                    for result in results
                    if not result.matchup.archived
                ),
                key=lambda row: (namer.sort_key(row.plan.hero.name), row.plan),
            )
        )
        covering = _covered_heroes(covered(session, deck_id, cards), namer)
        open_heroes = not_started(session, deck_id, cards)
        released, unreleased = matchup_views.split_by_release(
            open_heroes, core.today(), namer
        )
        if not repo.get_show_unreleased(session):
            unreleased = ()
        suggested = _suggested(session, deck, open_heroes, namer)
        archived = _archived_rows(results, deck, cards, namer)
        archive_notices, restore_notices = _notices(
            session, deck, results, archived, namer
        )
        to_archive = archive_rows(session, deck, cards, namer)
        target = rules_for(deck.format).min_match_deck
        legends = (
            len(matchup_lifecycle.missing_living_legends(session, deck, cards))
            if deck.format is Format.LL
            else None
        )
    return matchup_views.MatchupsTabView(
        rows,
        released,
        unreleased,
        suggested=suggested,
        archived=archived,
        archive_notices=archive_notices,
        restore_notices=restore_notices,
        covered=covering,
        archive_suggestions=to_archive,
        deck_target=target,
        living_legend_missing=legends,
    )


def create_living_legend_matchups(deck_id: int) -> list[str]:
    """Create an empty matchup for each missing Living Legend hero.

    Returns the heroes created; none on a deck of another format or when none
    is missing. Existing matchups are never touched.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        missing = matchup_lifecycle.missing_living_legends(session, deck, cards)
        made = matchup_lifecycle.create_matchups(session, deck, missing, cards)
        session.commit()
    return [key.name for key in made]


def _row(
    result: MatchupResult,
    default: TurnOrder,
    namer: HeroNamer,
    heroes: list[Card],
    tags: DeckTags,
) -> matchup_views.MatchupRowView:
    name = result.matchup.hero.name
    row = matchup_views.list_row(result, default, namer.title(name))
    target = parse_target(name)
    if target is None or target.kind is TargetKind.NAME:
        return row
    count = sum(target_covers(target, card, tags) for card in heroes)
    return replace(row, covers=matchup_views.covers_text(count))


def _traits(cards: CardDatabase, hero: CardKey) -> tuple[str, ...]:
    """Return the hero's traits; none for a target or a hero gone from the data."""
    return matchup_views.hero_traits(cards.get(hero)) if hero in cards else ()


def _covered_heroes(
    found: list[tuple[Card, tuple[Target, ...]]], namer: HeroNamer
) -> tuple[matchup_views.CoveredHero, ...]:
    ordered = sorted(found, key=lambda pair: namer.sort_key(pair[0].key.name))
    return tuple(
        matchup_views.CoveredHero(
            card.key.name,
            namer.label(card.key.name),
            ", ".join(target.title for target in by),
            matchup_views.hero_traits(card),
        )
        for card, by in ordered
    )


def _covered_labels(
    target: Target, heroes: list[Card], tags: DeckTags, namer: HeroNamer
) -> list[tuple[CardKey, str]]:
    """Return the heroes ``target`` covers with their labels, by label."""
    found = sorted(
        (card.key for card in heroes if target_covers(target, card, tags)),
        key=lambda key: namer.sort_key(key.name),
    )
    return [(key, namer.label(key.name)) for key in found]


def target_options(deck_id: int) -> tuple[matchup_views.TargetOption, ...]:
    """Return the targets that can get their first matchup, by title.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.

    """
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        offered = matchup_lifecycle.offered_targets(session, deck, cards)
        taken = {m.hero.name for m in plans.list_matchups(session, deck)}
        tags = plans.load_tags(session, deck)
        namer = _hero_namer(session, deck.format, cards)
        heroes = cards.heroes(deck.format)
    return tuple(
        matchup_views.TargetOption(
            target.name,
            target.label,
            tuple(text for _, text in _covered_labels(target, heroes, tags, namer)),
        )
        for target in offered
        if target.name not in taken
    )


def create_target(deck_id: int, name: str) -> None:
    """Create the plain matchup of the target with key name ``name``.

    Raises:
        ValueError: it is no target of the deck, or has a matchup.
        DeckNotFoundError: the deck was deleted.

    """
    with _write_session() as session:
        deck = repo.get_deck(session, deck_id)
        matchup_lifecycle.create_target(session, deck, CardKey(name), _cards())
        session.commit()


def _suggested(
    session: Session, deck: Deck, open_heroes: list[Card], namer: HeroNamer
) -> tuple[matchup_views.HeroEntry, ...]:
    """Return the suggested heroes still open and released (stale ones drop)."""
    noticed = set(plans.list_notices(session, deck, NoticeKind.SUGGESTED))
    released, _ = matchup_views.split_by_release(
        (card for card in open_heroes if card.key in noticed), core.today(), namer
    )
    return released


def _archived_rows(
    results: list[MatchupResult], deck: Deck, cards: CardDatabase, namer: HeroNamer
) -> tuple[matchup_views.ArchivedRow, ...]:
    rows = [
        matchup_views.ArchivedRow(
            result.matchup.key,
            result.matchup.key.display(namer.label(result.matchup.hero.name)),
            matchup_lifecycle.archive_reason(cards, result.matchup.hero, deck)
            or "archived",
            _traits(cards, result.matchup.hero),
        )
        for result in results
        if result.matchup.archived
    ]
    return tuple(
        sorted(rows, key=lambda row: (namer.sort_key(row.plan.hero.name), row.plan))
    )


def _notices(
    session: Session,
    deck: Deck,
    results: list[MatchupResult],
    archived: tuple[matchup_views.ArchivedRow, ...],
    namer: HeroNamer,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the archived and restored notice lines that still hold."""
    reasons = {row.plan.hero.name: row.reason for row in archived}
    live = {r.matchup.hero.name for r in results if not r.matchup.archived}
    gone = [
        f"{namer.label(key.name)}: {reasons[key.name]}"
        for key in plans.list_notices(session, deck, NoticeKind.ARCHIVED)
        if key.name in reasons
    ]
    back = [
        f"{namer.label(key.name)} is legal in {format_title(deck.format)} again; "
        "its matchup is back."
        for key in plans.list_notices(session, deck, NoticeKind.RESTORED)
        if key.name in live
    ]
    return tuple(gone), tuple(back)


def matchup_page(deck_id: int, plan: PlanKey) -> matchup_views.MatchupPageView | None:
    """Return the matchup page's view, or ``None`` when it can't be resolved.

    A default loadout that needs a choice gives a view with a ``message``.
    ``None`` for an unreadable decklist.

    Raises:
        DeckNotFoundError: no deck has ``deck_id``.
        MatchupNotFoundError: the deck has no matchup ``plan``.

    """
    cards = _cards()
    hero = plan.hero.name
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        _found(session, deck, plan)
        siblings = tuple(m.key for m in _hero_plans(session, deck, plan.hero))
        namer = _hero_namer(session, deck.format, cards)
        shown = namer.title(hero)
        title = f"{deck.name} vs. {plan.display(shown)}"
        target = parse_target(hero)
        full_name = hero if target is None and shown != hero else None
        page = None
        if target is not None and target.kind is not TargetKind.NAME:
            own = {m.hero for m in plans.list_matchups(session, deck)}
            tags = plans.load_tags(session, deck)
            found = _covered_labels(target, cards.heroes(deck.format), tags, namer)
            page = matchup_views.TargetPage(
                target.marker,
                tuple(
                    matchup_views.CoveredLine(text, key in own) for key, text in found
                ),
            )
        default = deck.turn_order_default
        try:
            result = resolve_matchup(session, deck_id, plan, cards, today=core.today())
        except LoadoutChoiceNeededError:
            return matchup_views.MatchupPageView(
                title,
                plan,
                shown,
                full_name,
                message=matchup_views.CHOICE_MESSAGE,
                plans=siblings,
                target=page,
            )
        except DeckListError, UnknownCardError, repo.NoDeckVersionError:
            return None
        pair_acks = plans.load_pair_acks(session, deck)
        archived_reason = (
            matchup_lifecycle.archive_reason(cards, plan.hero, deck) or "archived"
            if result.matchup.archived
            else None
        )
        rules = rules_for(deck.format)
        fat_deck_option = rules.allows_fat_deck
        editor = editor_view(session, deck, cards, result)
        pick = (
            heroes_to_pick(session, deck, cards, namer)
            if target is not None and target.kind is TargetKind.NAME
            else ()
        )
    matchup = result.matchup
    return matchup_views.MatchupPageView(
        title=title,
        plan=plan,
        label=shown,
        full_name=full_name,
        status=result.status,
        archived_reason=archived_reason,
        reasons=matchup_views.status_reasons(result),
        turn_order=matchup.turn_order,
        deck_turn_default=default,
        tag_turn_order=result.tags.turn_order(plan.hero),
        note=matchup.note,
        fat_deck=matchup.fat_deck,
        fat_deck_option=fat_deck_option,
        fabrary_name=matchup.fabrary_name,
        result=matchup_views.result_view(result, default),
        flags=matchup_views.flag_views(result, pair_acks),
        plans=siblings,
        preference=(
            matchup_views.preference_text(result, default, shown)
            if plan.built_in
            else ""
        ),
        target=page,
        editor=editor,
        heroes_to_pick=pick,
        without_hero=matchup_views.without_hero(plan.hero),
        deck_target=rules.min_match_deck,
    )


def matchup_delete_dialog(deck_id: int, plan: PlanKey) -> matchup_views.DeleteDialog:
    """Return the delete confirmation of the matchup: title, text and button.

    Raises:
        MatchupNotFoundError: the deck has no matchup ``plan``.
        DeckNotFoundError: no deck has ``deck_id``.

    """
    impact = matchup_delete_impact(deck_id, plan)
    cards = _cards()
    with _session() as session:
        deck = repo.get_deck(session, deck_id)
        count = len(_hero_plans(session, deck, plan.hero))
        label = _hero_namer(session, deck.format, cards).title(plan.hero.name)
    target = parse_target(plan.hero.name)
    facts = matchup_views.DeleteFacts(
        impact.hero_rules,
        impact.pairs,
        impact.last,
        impact.unreleased,
        target is not None and target.kind is not TargetKind.NAME,
        count,
    )
    return matchup_views.delete_dialog(plan, label, facts)
