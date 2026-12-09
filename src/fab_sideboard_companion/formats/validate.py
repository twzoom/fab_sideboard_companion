"""Deck-level validation: hero, decklist size, copy limits, legality, card pool.

``validate_deck`` checks a whole decklist. The helpers
(``legality_flags``, ``copy_limit``, ``copy_limit_flag``, ``restricted_flags``,
``unreleased_flag``) are public so that matchup validation reuses the same
checks and flag codes.

Card-pool rules (Flesh and Blood Comprehensive Rules, rules.fabtcg.com):

* 1.1.3: a card may be in the card-pool only if its supertypes (classes and
  talents, 2.11.6) are a subset of the hero's; generic cards have none (2.14.1a).
* 1.1.3b / 2.14.1b: a hybrid card (``"Guardian / Warrior"``) may be included as
  though it had only one of its two supertype sets.
* 8.3.16 Essence: the hero's deck may hold cards of the listed supertypes as
  though the hero had them.
* 8.3.7 Specialization: ``"[HERO] Specialization"`` only if the hero's moniker
  (2.7.3) is HERO, so young and adult versions of a hero share it.
* Hero-named types (owner decision, like Specialization): a card whose type
  line names a hero's moniker (``"Scurv Companion"``, ``"Arakni Mentor"``;
  ``Card.named_heroes``) only if the hero has that moniker.
* 8.1.10a Mentor: only with a young hero.
* Hero deckbuilding text: only the Emperor's "only red cards in your deck" is
  applied (``domain/hero_restrictions.py``), to deck cards, not equipment.
* 8.3.21a / 8.3.46a: Ephemeral and Incarnate cards can't be in the card-pool.
* 8.3.6 Legendary: one copy; 8.3.40 Unlimited: any number of copies.
* Restricted cards (Living Legend's list, ``Card.restricted``): one copy in
  total per name, all colors together (owner decision).
* Unreleased cards (owner decision): legal, but a warning names
  them and their release dates until the day they are released.
"""

import datetime as dt
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import to_slug
from fab_sideboard_companion.domain.enums import FlagLevel
from fab_sideboard_companion.domain.flags import Flag, FlagSet
from fab_sideboard_companion.domain.hero_restrictions import restriction_violated
from fab_sideboard_companion.formats.rules import rules_for

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.domain.cards import Card, CardKey
    from fab_sideboard_companion.domain.decklist import DeckList
    from fab_sideboard_companion.domain.enums import Format
    from fab_sideboard_companion.formats.rules import FormatRules

HERO_NOT_LEGAL = "deck.hero_not_legal"
HERO_BANNED = "deck.hero_banned"
DECKLIST_TOO_LARGE = "deck.decklist_too_large"
DECKLIST_UNDER_MAX = "deck.decklist_under_max"
TOO_MANY_COPIES = "deck.too_many_copies"
TOO_MANY_RESTRICTED = "deck.too_many_restricted"
CARD_NOT_LEGAL = "deck.card_not_legal"
CARD_BANNED = "deck.card_banned"
SUPERTYPE_MISMATCH = "deck.supertype_mismatch"
SPECIALIZATION_MISMATCH = "deck.specialization_mismatch"
NAMED_HERO_MISMATCH = "deck.named_hero_mismatch"
MENTOR_NEEDS_YOUNG_HERO = "deck.mentor_needs_young_hero"
NOT_IN_CARD_POOL = "deck.not_in_card_pool"
HERO_RESTRICTION = "deck.hero_restriction"
CARDS_UNRELEASED = "deck.cards_unreleased"

LEGALITY_CODES = frozenset({HERO_NOT_LEGAL, HERO_BANNED, CARD_NOT_LEGAL, CARD_BANNED})
"""Codes that follow the card data's legality (bans move over time).

Real-data tests and the sample script ignore these errors, so a ban or a hero
reaching Living Legend never breaks them.
"""

DECKLIST_SUBJECT = "decklist"
RESTRICTED_COPIES = 1

_SPECIALIZATION_SUFFIX = "-specialization"
_EXCLUDED_KEYWORDS = ("ephemeral", "incarnate")


def display_name(slug: str) -> str:
    """Return a slug as a readable name for messages.

    Each hyphen-separated word gets a capital first letter and keeps the rest:
    ``"data-doll"`` is ``"Data Doll"``, ``"ruu'di"`` is ``"Ruu'di"``.
    """
    return " ".join(word[:1].upper() + word[1:] for word in slug.split("-"))


def _names(slugs: frozenset[str], sep: str) -> str:
    return sep.join(display_name(slug) for slug in sorted(slugs))


def legality_flags(card: Card, fmt: Format) -> list[Flag]:
    """Return an error if ``card`` is not legal or is banned in ``fmt``.

    Living Legend cards are not CC legal (their ``legality`` is already False).
    A hero gets ``HERO_NOT_LEGAL``/``HERO_BANNED``, other cards
    ``CARD_NOT_LEGAL``/``CARD_BANNED``. The subject is the card key.
    """
    hero = card.is_hero
    condition = {"card": card.key, "format": fmt}
    what = "Hero" if hero else "Card"
    if not card.legality.get(fmt, False):
        why = " (Living Legend)" if card.living_legend else ""
        return [
            Flag.create(
                FlagLevel.ERROR,
                HERO_NOT_LEGAL if hero else CARD_NOT_LEGAL,
                f"{what} {card.key} is not legal in {fmt.value}{why}",
                str(card.key),
                condition=condition,
            )
        ]
    if card.banned.get(fmt, False):
        return [
            Flag.create(
                FlagLevel.ERROR,
                HERO_BANNED if hero else CARD_BANNED,
                f"{what} {card.key} is banned in {fmt.value}",
                str(card.key),
                condition=condition,
            )
        ]
    return []


def copy_limit(card: Card, rules: FormatRules) -> int | None:
    """Return the most copies of ``card`` allowed, or None for Unlimited."""
    if "unlimited" in card.keywords:
        return None
    return rules.legendary_copies if card.legendary else rules.max_copies


def copy_limit_flag(card: Card, count: int, rules: FormatRules) -> Flag | None:
    """Return an error if ``count`` copies of ``card`` exceed its copy limit."""
    limit = copy_limit(card, rules)
    if limit is None or count <= limit:
        return None
    legendary = " (Legendary)" if card.legendary else ""
    return Flag.create(
        FlagLevel.ERROR,
        TOO_MANY_COPIES,
        f"{count} copies of {card.key}, at most {limit} allowed{legendary}",
        str(card.key),
        condition={"card": card.key, "count": count, "max": limit},
    )


def restricted_flags(
    counts: Mapping[CardKey, int], cards: Mapping[CardKey, Card], fmt: Format
) -> list[Flag]:
    """Return an error per name with too many restricted copies in ``fmt``.

    The copies in ``counts`` of every key whose card (from ``cards``, which
    holds every key of ``counts``) is restricted in ``fmt`` are summed by name;
    more than ``RESTRICTED_COPIES`` is an error. The subject is the card name.
    """
    restricted: dict[str, list[CardKey]] = {}
    for key in sorted(counts):
        if cards[key].restricted.get(fmt, False):
            restricted.setdefault(key.name, []).append(key)
    flags: list[Flag] = []
    for name, keys in restricted.items():
        count = sum(counts[key] for key in keys)
        if count <= RESTRICTED_COPIES:
            continue
        colors = " (all colors together)" if len(keys) > 1 else ""
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                TOO_MANY_RESTRICTED,
                f"{count} copies of {name}{colors}, at most {RESTRICTED_COPIES} "
                f"allowed: restricted in {fmt.value}",
                name,
                condition={"name": name, "format": fmt, "count": count, "keys": keys},
            )
        )
    return flags


def unreleased_flag(
    cards: Iterable[Card], today: dt.date, subject: str = DECKLIST_SUBJECT
) -> Flag | None:
    """Return a warning naming the cards not released on ``today``, or None.

    ``today`` is the system date (callers pass it; tests pass a fixed one).
    Unreleased cards are legal (owner decision), so this is a
    warning, and it goes away on the release date. A card without a known
    release date is unreleased and named with "release date unknown" (owner
    decision), after the dated ones. The condition is the cards
    with their release dates (``None`` when unknown), so an acknowledgment
    lasts until that set changes.
    """
    unreleased = {
        card.key: card.release_date for card in cards if not card.released_by(today)
    }
    if not unreleased:
        return None
    named = ", ".join(
        f"{key} on {date.isoformat()}"
        if date is not None
        else f"{key} (release date unknown)"
        for key, date in sorted(
            unreleased.items(), key=lambda item: (item[1] or dt.date.max, item[0])
        )
    )
    return Flag.create(
        FlagLevel.WARNING,
        CARDS_UNRELEASED,
        f"Not released yet: {named}",
        subject,
        condition={
            "cards": {
                key: None if date is None else date.isoformat()
                for key, date in unreleased.items()
            }
        },
    )


def hero_supertypes(hero: Card) -> frozenset[str]:
    """Supertypes a hero's card-pool may use: its own plus its Essence."""
    return hero.supertypes | hero.essence


def specializations(card: Card) -> frozenset[str]:
    """Hero monikers named by the card's Specialization keywords, as slugs.

    ``"Dromai or Fai Specialization"`` names two heroes.
    """
    names: set[str] = set()
    for keyword in card.keywords:
        if keyword.endswith(_SPECIALIZATION_SUFFIX):
            names.update(keyword.removesuffix(_SPECIALIZATION_SUFFIX).split("-or-"))
    return frozenset(names)


def has_moniker(hero: Card, moniker: str) -> bool:
    """Whether the hero's moniker is ``moniker`` (a slug, e.g. ``"data-doll"``).

    The data has no moniker field. The moniker is taken to be a run of whole
    words in the part of the name before the first comma: ``Ser Boltyn,
    Breaker of Dawn`` has ``boltyn``, ``Dash I/O`` has ``dash``, ``Data Doll
    MKII`` has ``data-doll``.
    """
    personal = to_slug(hero.key.name.split(",", 1)[0])
    return f"-{moniker}-" in f"-{personal}-"


def card_pool_flags(card: Card, hero: Card) -> list[Flag]:
    """Return errors for a card the hero may not have in its card-pool.

    Checks supertypes (incl. hybrid and Essence), Specialization, hero-named
    types (``Card.named_heroes``), Mentor and
    Ephemeral/Incarnate and the hero's deckbuilding restriction (Emperor only;
    Shiyana, Brutus, The Librarian, Brevant and Ruu'di are not applied).
    """
    flags: list[Flag] = []
    subject = str(card.key)
    condition = {"card": card.key, "hero": hero.key}
    allowed = hero_supertypes(hero)
    options = card.hybrid_supertypes or (card.supertypes,)
    if not any(option <= allowed for option in options):
        needs = " or ".join(_names(option - allowed, "/") for option in options)
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                SUPERTYPE_MISMATCH,
                f"{card.key} needs class/talent {needs}, which {hero.key} lacks",
                subject,
                condition=condition,
            )
        )
    monikers = specializations(card)
    if monikers and not any(has_moniker(hero, name) for name in monikers):
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                SPECIALIZATION_MISMATCH,
                f"{card.key} is a {_names(monikers, ' or ')} Specialization, "
                f"not for {hero.key}",
                subject,
                condition=condition,
            )
        )
    named = card.named_heroes
    if named and not any(has_moniker(hero, name) for name in named):
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                NAMED_HERO_MISMATCH,
                f"{card.key} is a {_names(named, ' or ')} card (its type line names "
                f"the hero), not for {hero.key}",
                subject,
                condition=condition,
            )
        )
    if "mentor" in card.types and "young" not in hero.types:
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                MENTOR_NEEDS_YOUNG_HERO,
                f"{card.key} is a Mentor and needs a young hero",
                subject,
                condition=condition,
            )
        )
    flags.extend(
        Flag.create(
            FlagLevel.ERROR,
            NOT_IN_CARD_POOL,
            f"{card.key} has {keyword.capitalize()} and can't be in a deck",
            subject,
            condition={"card": card.key, "keyword": keyword},
        )
        for keyword in _EXCLUDED_KEYWORDS
        if keyword in card.keywords
    )
    broken = restriction_violated(hero, card)
    if broken is not None:
        flags.append(
            Flag.create(
                FlagLevel.ERROR,
                HERO_RESTRICTION,
                f'{card.key} breaks the deckbuilding text of {hero.key}: "'
                f'{broken.phrase}"',
                subject,
                condition={
                    "card": card.key,
                    "hero": hero.key,
                    "allowed_pitches": sorted(broken.allowed_pitches),
                },
            )
        )
    return flags


def _size_flags(total: int, rules: FormatRules) -> list[Flag]:
    condition = {"total": total, "max": rules.max_decklist}
    if total > rules.max_decklist:
        return [
            Flag.create(
                FlagLevel.ERROR,
                DECKLIST_TOO_LARGE,
                f"Decklist has {total} cards, at most {rules.max_decklist} allowed",
                DECKLIST_SUBJECT,
                condition=condition,
            )
        ]
    if total < rules.max_decklist:
        return [
            Flag.create(
                FlagLevel.WARNING,
                DECKLIST_UNDER_MAX,
                f"Decklist has {total} cards, under the maximum of "
                f"{rules.max_decklist}",
                DECKLIST_SUBJECT,
                condition=condition,
            )
        ]
    return []


def validate_deck(
    decklist: DeckList, db: CardDatabase, fmt: Format, *, today: dt.date
) -> FlagSet:
    """Validate a decklist against the rules of ``fmt`` on the date ``today``.

    Flags: hero legality (``HERO_NOT_LEGAL``, ``HERO_BANNED``), decklist size
    (``DECKLIST_TOO_LARGE`` error, ``DECKLIST_UNDER_MAX`` warning), copy limits
    over all zones (``TOO_MANY_COPIES``), restricted cards over all zones
    (``TOO_MANY_RESTRICTED``), card legality (``CARD_NOT_LEGAL``,
    ``CARD_BANNED``), card-pool fit (``SUPERTYPE_MISMATCH``,
    ``SPECIALIZATION_MISMATCH``, ``NAMED_HERO_MISMATCH``,
    ``MENTOR_NEEDS_YOUNG_HERO``, ``NOT_IN_CARD_POOL``, ``HERO_RESTRICTION``)
    and cards (hero included) not released on ``today`` (``CARDS_UNRELEASED``
    warning). ``today`` is the system date; tests pass a fixed one. The
    match-deck size is a matchup check.

    Raises:
        UnknownCardError: for a card that is not in ``db``.

    """
    rules = rules_for(fmt)
    hero = db.get(decklist.hero)
    flags = legality_flags(hero, fmt)
    flags += _size_flags(decklist.decklist_total, rules)
    keys = (
        decklist.main
        + decklist.default_loadout
        + decklist.side_cards
        + decklist.side_equipment
        + decklist.demi_heroes
    )
    cards: dict[CardKey, Card] = {}
    counts: dict[CardKey, int] = {}
    for key in sorted(keys):
        card = db.get(key)
        cards[key] = card
        counts[key] = decklist.total_copies(key)
        limit_flag = copy_limit_flag(card, counts[key], rules)
        if limit_flag is not None:
            flags.append(limit_flag)
        flags += legality_flags(card, fmt)
        flags += card_pool_flags(card, hero)
    flags += restricted_flags(counts, cards, fmt)
    unreleased = unreleased_flag([hero, *cards.values()], today)
    if unreleased is not None:
        flags.append(unreleased)
    return FlagSet(flags)
