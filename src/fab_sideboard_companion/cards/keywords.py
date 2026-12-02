"""Keywords from the bold terms of a card's text (owner decision 2026-11-15).

The card vault's textbox marks keywords in bold (``**Go again**``). Every bold
term that is a known keyword counts, also one the card gives to other cards
(``target attack gets **go again**``). Known keywords are:

* the vocabulary ``KEYWORDS`` (slugs; seeded from the community data set's
  ``card_keywords`` v8.2.0 plus keyword-like bold terms of the vault data);
  a keyword in ``NUMBERED_KEYWORDS`` also takes a number or ``X``
  (``ward-10``, ``arcane-barrier-x``) and keeps it;
* ``<moniker> Specialization`` (``dromai-or-fai-specialization``);
* ``Essence of <supertypes>`` (``essence-of-earth-ice-and-lightning``; commas
  dropped).

Compounds split: ``Legendary Viserai Specialization`` gives ``legendary`` and
``viserai-specialization``; ``Legend of the Watery Grave`` gives ``legendary``
and ``watery-grave`` (``COMPOUND_KEYWORDS``). Ability labels (``Action``, ``Once per Turn
Instant``, ...), the ``Attack`` effect, inflected forms (``boosted``) and type
words are not keywords: they are listed in ``NON_KEYWORDS`` after review. A
bold term in neither list is an unreviewed keyword (owner decision 2026-12-01):
it counts until the owner decides, and ``cards/review.py`` lists it after a
fetch.
"""

import re

from fab_sideboard_companion.domain.cards import SUPERTYPES, to_slug

KEYWORDS = frozenset(
    {
        # community v8.2.0 card_keywords (labels and Essence pieces left out)
        "ambush", "amp", "arcane-barrier", "arcane-shelter", "awaken", "battleworn",
        "beat-chest", "blade-break", "blood-debt", "boost", "channel-earth",
        "channel-ice", "channel-lightning", "charge", "clash", "cloaked", "combo",
        "contract", "crank", "crush", "decompose", "dominate",
        "earth-and-ice-fusion", "earth-and-lightning-fusion",
        "earth-and/or-ice-fusion", "earth-and/or-lightning-fusion", "earth-bond",
        "earth-fusion", "ephemeral", "evo-upgrade", "fragment", "freeze",
        "galvanize", "go-again", "go-fish", "guardwell", "heave", "heavy",
        "high-tide", "ice-and-lightning-fusion", "ice-and/or-lightning-fusion",
        "ice-bond", "ice-fusion", "intimidate", "legendary", "lightning-bond",
        "lightning-flow", "lightning-fusion", "mark", "material", "meld",
        "mirage", "modular", "negate", "opt", "overpower", "pairs", "perched",
        "phantasm", "piercing", "protect", "quell", "quickstrike", "reload",
        "reprise", "retrieve", "rune-gate", "rupture", "scrap", "sharpen",
        "solflare", "spectra", "spellvoid", "starfall", "steal", "stealth",
        "surge", "suspense", "temper", "the-crowd-boos", "the-crowd-cheers",
        "tower", "transcend", "transform", "unity", "universal", "unlimited",
        "wager", "ward", "watery-grave",
        # added from the vault data (2026-11-15, newer sets)
        "binds", "cure", "decay", "incarnate",
        "return-to-the-brood", "shadow-resist", "traverse", "unfreeze", "unique",
        "usurp", "veil",
    }
)  # fmt: skip
"""Every known keyword (except Specialization and Essence), as slugs."""

NUMBERED_KEYWORDS = frozenset(
    {
        "amp", "arcane-barrier", "arcane-shelter", "heave", "opt", "piercing",
        "quell", "shadow-resist", "spellvoid", "ward",
    }
)  # fmt: skip
"""Keywords that also take a number or ``X`` (``ward-10``, ``opt-x``)."""

NON_KEYWORDS = frozenset(
    {
        # ability labels and the Attack effect
        "action", "attack", "attack-reaction", "defense-reaction", "instant",
        "once-per-turn-action", "once-per-turn-attack-reaction",
        "once-per-turn-defense-reaction", "once-per-turn-instant",
        "one-per-turn-action", "twice-per-turn-action", "twice-per-turn-instant",
        "thrice-per-turn-instant",
        # inflected forms of keywords (a reference, not the keyword itself)
        "beaten-chest", "boosted", "boosting", "charged", "clashes", "cranked",
        "cures", "earth-fused", "frozen", "fuse", "fused", "ice-fuse",
        "ice-fused", "intimidated", "lightning-fused", "marked", "protects",
        "scrapped", "transcended", "transforms", "wagered", "wagers",
        # "a card with specialization"; a card type
        "specialization", "mentor",
    }
)  # fmt: skip
"""Bold terms reviewed as not keywords (see the module docstring)."""

COMPOUND_KEYWORDS = {"legend-of-the-watery-grave": ("legendary", "watery-grave")}
"""Bold terms that stand for several keywords (as the community data read them)."""

_BOLD = re.compile(r"\*\*(.*?)\*\*", re.DOTALL)
_REMINDER = re.compile(r"_\(.*?\)_", re.DOTALL)
_NUMBER = re.compile(r"(?P<name>.+)-(?P<number>\d+|x)")
_SPECIALIZATION_SUFFIX = "-specialization"
_ESSENCE_PREFIX = "essence-of-"
_LEGENDARY_PREFIX = "legendary-"


def bold_terms(text: str) -> list[str]:
    """Return the bold terms of a textbox as slugs, in order.

    Reminder text (``_(...)_``) is not the card's own text and is removed
    first. Blank bold markers (``****``) are skipped; commas are dropped
    (``Essence of Earth, Ice, and Lightning``).
    """
    own = _REMINDER.sub(" ", text)
    terms = (to_slug(match.replace(",", " ")) for match in _BOLD.findall(own))
    return [term for term in terms if term]


def is_specialization(slug: str) -> bool:
    """Whether ``slug`` is a ``<moniker> Specialization`` keyword."""
    return slug.endswith(_SPECIALIZATION_SUFFIX) and slug != "specialization"


def essence_supertypes(slug: str) -> frozenset[str] | None:
    """Return what an ``Essence of ...`` keyword grants, or None if not one.

    ``essence-of-earth-ice-and-lightning`` grants earth, ice and lightning
    (CR 8.3.16). Every word after ``of`` must be a supertype or ``and``.
    """
    if not slug.startswith(_ESSENCE_PREFIX):
        return None
    words = slug.removeprefix(_ESSENCE_PREFIX).split("-")
    granted = frozenset(word for word in words if word != "and")
    if not granted or not granted <= SUPERTYPES:
        return None
    return granted


def is_keyword(slug: str) -> bool:
    """Whether a (non-compound) term slug is a known keyword."""
    if slug in KEYWORDS or is_specialization(slug):
        return True
    if essence_supertypes(slug) is not None:
        return True
    match = _NUMBER.fullmatch(slug)
    return match is not None and match["name"] in NUMBERED_KEYWORDS


def split_term(slug: str) -> list[str]:
    """Split a compound term: ``legendary-viserai-specialization`` -> both parts.

    A ``Legendary`` prefix in front of another keyword splits off, also in front
    of an unreviewed term (so ``Card.legendary`` holds before the owner decides
    it); the terms in ``COMPOUND_KEYWORDS`` give their keywords.
    """
    if slug in COMPOUND_KEYWORDS:
        return list(COMPOUND_KEYWORDS[slug])
    rest = slug.removeprefix(_LEGENDARY_PREFIX)
    if rest != slug and rest and rest not in NON_KEYWORDS:
        return ["legendary", rest]
    return [slug]


def parse_keywords(text: str) -> frozenset[str]:
    """Return the keywords among the bold terms of ``text``.

    Known keywords and unreviewed terms (``unknown_terms``) count; only the
    reviewed ``NON_KEYWORDS`` do not.
    """
    return frozenset(
        part
        for term in bold_terms(text)
        for part in split_term(term)
        if part not in NON_KEYWORDS
    )


def unknown_terms(text: str) -> set[str]:
    """Return the bold terms of ``text`` that are neither keywords nor reviewed."""
    return {
        part
        for term in bold_terms(text)
        for part in split_term(term)
        if not is_keyword(part) and part not in NON_KEYWORDS
    }
