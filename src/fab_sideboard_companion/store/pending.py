"""A deck's pending sync review (migration ``0011``).

Same conventions as ``repo`` and ``plans``: the ``Session`` comes first, writes
flush and never commit, the ``Deck`` must be loaded in that session. The stage
is opaque JSON here, owned and validated by ``changes/review.py`` (store never
imports changes). Nothing here stamps ``Deck.modified_at``: a pending review is
not a change to the approved deck.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import delete
from sqlmodel import col, select

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import (
    Choice,
    FixKind,
    Pitch,
    PlanKind,
)
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.store import repo
from fab_sideboard_companion.store._session import check_session, flushed_id
from fab_sideboard_companion.store.models import (
    PendingChoiceRow,
    PendingCoreRow,
    PendingFixRow,
    PendingReviewRow,
)

if TYPE_CHECKING:
    from sqlmodel import Session

    from fab_sideboard_companion.store.models import Deck


@dataclass(frozen=True, slots=True)
class StoredFix:
    """The fix chosen for the break of ``rule_id`` on ``card``."""

    rule_id: str
    card: CardKey
    fix: FixKind
    replacement: CardKey | None = None


def _deck_id(session: Session, deck: Deck) -> int:
    check_session(session, deck)
    return flushed_id(deck)


def _clear(session: Session, deck_id: int) -> None:
    for table in (PendingReviewRow, PendingChoiceRow, PendingFixRow, PendingCoreRow):
        session.exec(delete(table).where(col(table.deck_id) == deck_id))


def save_pending(session: Session, deck: Deck, stage_json: str) -> None:
    """Store ``stage_json`` as the deck's pending review; flush.

    Replaces an earlier one and drops its choices and fixes.
    """
    deck_id = _deck_id(session, deck)
    _clear(session, deck_id)
    session.add(PendingReviewRow(deck_id=deck_id, at=repo.now(), stage_json=stage_json))
    session.flush()


def load_pending(session: Session, deck: Deck) -> str | None:
    """Return the deck's pending stage JSON, ``None`` when there is none."""
    deck_id = _deck_id(session, deck)
    return session.exec(
        select(PendingReviewRow.stage_json).where(PendingReviewRow.deck_id == deck_id)
    ).first()


def replace_stage(session: Session, deck: Deck, stage_json: str) -> None:
    """Replace the pending stage but keep its choices and fixes; flush.

    Raises:
        LookupError: the deck has no pending review.

    """
    deck_id = _deck_id(session, deck)
    row = session.exec(
        select(PendingReviewRow).where(PendingReviewRow.deck_id == deck_id)
    ).first()
    if row is None:
        msg = f"Deck {deck_id} has no pending review"
        raise LookupError(msg)
    row.stage_json = stage_json
    session.add(row)
    session.flush()


def delete_pending(session: Session, deck: Deck) -> None:
    """Delete the deck's pending review with its choices and fixes; flush."""
    _clear(session, _deck_id(session, deck))
    session.flush()


def _choice_rows(
    session: Session, deck_id: int, key: PlanKey
) -> list[PendingChoiceRow]:
    query = select(PendingChoiceRow).where(
        PendingChoiceRow.deck_id == deck_id,
        PendingChoiceRow.hero_name == key.hero.name,
        PendingChoiceRow.kind == key.kind,
        PendingChoiceRow.variant_name == key.name,
    )
    return list(session.exec(query).all())


def rename_hero(session: Session, deck_id: int, old: str, new: str) -> None:
    """Move the saved choices of the opponent ``old`` to ``new``; flush."""
    query = select(PendingChoiceRow).where(
        PendingChoiceRow.deck_id == deck_id, PendingChoiceRow.hero_name == old
    )
    for row in session.exec(query).all():
        row.hero_name = new
        session.add(row)
    session.flush()


def set_choice(
    session: Session, deck: Deck, key: PlanKey, cause_ref: str, choice: Choice
) -> None:
    """Save the choice for one cause in one matchup; flush."""
    deck_id = _deck_id(session, deck)
    rows = _choice_rows(session, deck_id, key)
    row = next((r for r in rows if r.cause_ref == cause_ref), None)
    if row is None:
        row = PendingChoiceRow(
            deck_id=deck_id,
            hero_name=key.hero.name,
            kind=key.kind,
            variant_name=key.name,
            cause_ref=cause_ref,
            choice=choice,
        )
    row.choice = choice
    session.add(row)
    session.flush()


def delete_choices(session: Session, deck: Deck, key: PlanKey) -> None:
    """Delete the saved choices of the matchup ``key``; flush."""
    for row in _choice_rows(session, _deck_id(session, deck), key):
        session.delete(row)
    session.flush()


def rename_choices(session: Session, deck: Deck, key: PlanKey, new: PlanKey) -> None:
    """Move the saved choices of a plan to its new key (renamed or reassigned); flush.

    Choices left under the new key (not another spelling of ``key``) go first.
    """
    if new != key:
        delete_choices(session, deck, new)
    for row in _choice_rows(session, _deck_id(session, deck), key):
        row.hero_name = new.hero.name
        row.kind = new.kind
        row.variant_name = new.name
        session.add(row)
    session.flush()


def load_choices(session: Session, deck: Deck) -> dict[tuple[PlanKey, str], Choice]:
    """Return the saved choices by (plan, cause ref)."""
    deck_id = _deck_id(session, deck)
    rows = session.exec(
        select(PendingChoiceRow).where(PendingChoiceRow.deck_id == deck_id)
    ).all()
    return {
        (
            PlanKey(CardKey(row.hero_name), PlanKind(row.kind), row.variant_name),
            row.cause_ref,
        ): Choice(row.choice)
        for row in rows
    }


def set_fix(session: Session, deck: Deck, fix: StoredFix) -> None:
    """Save the fix chosen for one (rule, card) break; flush."""
    deck_id = _deck_id(session, deck)
    row = session.exec(
        select(PendingFixRow).where(
            PendingFixRow.deck_id == deck_id,
            PendingFixRow.rule_id == fix.rule_id,
            PendingFixRow.card_name == fix.card.name,
            PendingFixRow.card_pitch == fix.card.pitch.value,
        )
    ).first()
    if row is None:
        row = PendingFixRow(
            deck_id=deck_id,
            rule_id=fix.rule_id,
            card_name=fix.card.name,
            card_pitch=fix.card.pitch.value,
            fix=fix.fix,
        )
    row.fix = fix.fix
    row.replacement_name = None if fix.replacement is None else fix.replacement.name
    row.replacement_pitch = (
        None if fix.replacement is None else fix.replacement.pitch.value
    )
    session.add(row)
    session.flush()


def clear_fix(session: Session, deck: Deck, rule_id: str, card: CardKey) -> None:
    """Remove the saved fix of one (rule, card) break; flush."""
    deck_id = _deck_id(session, deck)
    session.exec(
        delete(PendingFixRow).where(
            col(PendingFixRow.deck_id) == deck_id,
            col(PendingFixRow.rule_id) == rule_id,
            col(PendingFixRow.card_name) == card.name,
            col(PendingFixRow.card_pitch) == card.pitch.value,
        )
    )
    session.flush()


def load_fixes(session: Session, deck: Deck) -> tuple[StoredFix, ...]:
    """Return the saved fixes, in the order they were saved."""
    deck_id = _deck_id(session, deck)
    rows = session.exec(
        select(PendingFixRow)
        .where(PendingFixRow.deck_id == deck_id)
        .order_by(col(PendingFixRow.id))
    ).all()
    return tuple(
        StoredFix(
            rule_id=row.rule_id,
            card=CardKey(row.card_name, Pitch(row.card_pitch)),
            fix=FixKind(row.fix),
            replacement=(
                None
                if row.replacement_name is None or row.replacement_pitch is None
                else CardKey(row.replacement_name, Pitch(row.replacement_pitch))
            ),
        )
        for row in rows
    )


def set_core(session: Session, deck: Deck, key: CardKey, *, core: bool) -> None:
    """Save the answer for the suggested core lock of ``key``; flush."""
    deck_id = _deck_id(session, deck)
    row = session.exec(
        select(PendingCoreRow).where(
            PendingCoreRow.deck_id == deck_id,
            PendingCoreRow.name == key.name,
            PendingCoreRow.pitch == key.pitch.value,
        )
    ).first()
    if row is None:
        row = PendingCoreRow(
            deck_id=deck_id, name=key.name, pitch=key.pitch.value, core=core
        )
    row.core = core
    session.add(row)
    session.flush()


def load_core(session: Session, deck: Deck) -> dict[CardKey, bool]:
    """Return the saved core answers by card."""
    deck_id = _deck_id(session, deck)
    rows = session.exec(
        select(PendingCoreRow).where(PendingCoreRow.deck_id == deck_id)
    ).all()
    return {CardKey(row.name, Pitch(row.pitch)): row.core for row in rows}
