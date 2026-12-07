"""Keywords from the bold terms of a card's text (owner decision).

The card vault's textbox marks keywords in bold (``**Go again**``). Every bold
term that is a known keyword counts, also one the card gives to other cards
(``target attack gets **go again**``). Known keywords are:

* the vocabulary ``KEYWORDS`` (slugs); a keyword in ``NUMBERED_KEYWORDS`` also
  takes a number or ``X`` (``ward-10``, ``arcane-barrier-x``) and keeps it;
* ``<moniker> Specialization`` (``dromai-or-fai-specialization``);
* ``Essence of <supertypes>`` (``essence-of-earth-ice-and-lightning``; commas
  dropped).

Compounds split: ``Legendary Viserai Specialization`` gives ``legendary`` and
``viserai-specialization``; ``Legend of the Watery Grave`` gives ``legendary``
and ``watery-grave`` (``COMPOUND_KEYWORDS``). Ability labels (``Action``, ``Once per Turn
Instant``, ...), the ``Attack`` effect, inflected forms (``boosted``) and type
words are not keywords: they are listed in ``NON_KEYWORDS`` after review. A
bold term in neither list is an unreviewed keyword (owner decision):
it counts until the owner decides, and ``cards/review.py`` lists it after a
fetch.

``keyword_ways`` tells how the text has each keyword (``KeywordWay``):
unconditional, conditional (a grant to other cards included), or only a
reference that the card does not have (``If it has **stealth**``). Mentions
are told by reviewed clause endings (``REFERENCE_PHRASES``,
``HAVING_PHRASES``); an unreviewed one counts as conditional and is listed
after a fetch (owner decision).
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import SUPERTYPES, to_slug

if TYPE_CHECKING:
    from collections.abc import Iterator

KEYWORDS = frozenset(
    {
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
"""Bold terms that stand for several keywords."""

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


class KeywordWay(StrEnum):
    """How a card's text has a keyword (owner decision).

    ``UNCONDITIONAL``: printed on its own (a keyword line, its own sentence, an
    ability label such as ``**Combo** - If ...``). ``CONDITIONAL``: anything the
    text has to make happen: a condition, a trigger, an activated ability, or
    a grant to something else. ``REFERENCE``: only mentioned
    (``If it has **stealth**``); the card does not have it.
    """

    UNCONDITIONAL = "unconditional"
    CONDITIONAL = "conditional"
    REFERENCE = "reference"


REFERENCE_PHRASES = frozenset(
    {
        # has / with: "If it has **stealth**", "your attacks with **combo**"
        "if it has", "if this has", "card with", "cards with", "attack with",
        "attacks with", "aura with", "you control with",
        # inside a condition: "Whenever you **boost**", "When you win a **clash**"
        "when", "when you", "whenever you", "win a", "wins a", "complete a",
        "in a", "from a", "lose from", "destroyed by", "pay a",
        # "The next attack you **charge**", "banished by **intimidate**"
        "attack you", "card you", "banished by", "equal to their",
    }
)  # fmt: skip
"""Reviewed clause endings before a keyword that only mention it.

A clause is the text before the keyword back to the last ``.``, ``,``, ``;``,
``:`` or paragraph start, lowercased (see ``_clause``). The longest phrase of
``REFERENCE_PHRASES`` and ``HAVING_PHRASES`` the clause ends with decides.
"""

HAVING_PHRASES = frozenset({"this has", "permanent has", "ally with", "then you"})
"""Reviewed clause endings before a keyword the card has or gives (conditional)."""

SPLIT_MARK = "||"
"""How the vault joins the halves of a split card's name, type line and text."""

_PARAGRAPH = re.compile(r"\{br\}|\n|\|\|")
"""A line break, or ``SPLIT_MARK`` between a split card's halves."""
_SENTENCE = re.compile(r"[.!?]")
_CLAUSE = re.compile(r"[.!?,;:]")
_SYMBOL = re.compile(r"\{[a-z]+\}")
_LABEL_DASH = re.compile("\\s*(?:--|-|\\u2013|\\u2014)\\s")
"""A label's dash: hyphens, an en or an em dash (``re`` reads the escapes)."""
_HAS_WITH = re.compile(r"\b(?:has|have|had|with|without|you|by|their)$")
"""Clause endings that make a mention: "card with", "the next attack you"."""
_CONDITION = re.compile(
    r"(?:if|when|whenever|while|unless|as long as|the (?:first|next) time"
    r"|each time)\b"
)
_GRANT = re.compile(r"\b(?:gets?|gains?|has|have)\b")
_JOINER = re.compile(r"\s+(?:and|or)\s+")


@dataclass(frozen=True, slots=True)
class _Occurrence:
    keyword: str
    way: KeywordWay
    phrase: str | None = None
    """The clause, when it matches no reviewed phrase (listed for review)."""


def _clause(before: str) -> str:
    """Return the clause before a keyword, normalized for the phrase lists."""
    sentence = _CLAUSE.split(_BOLD.sub(r"\1", before))[-1]
    plain = _SYMBOL.sub(" ", sentence).replace("*", " ")
    return " ".join(plain.lower().split())


def _reviewed(clause: str) -> KeywordWay | None:
    """Return the way the longest reviewed phrase ending ``clause`` gives."""
    found = [
        (len(phrase), way)
        for phrases, way in (
            (REFERENCE_PHRASES, KeywordWay.REFERENCE),
            (HAVING_PHRASES, KeywordWay.CONDITIONAL),
        )
        for phrase in phrases
        if clause == phrase or clause.endswith(f" {phrase}")
    ]
    return max(found)[1] if found else None


def _is_own(before: str, after: str) -> bool:
    """Whether a keyword stands on its own: no sentence around it."""
    rest = _BOLD.sub("", before).strip(" ,")
    if rest and not _SENTENCE.fullmatch(rest[-1]):
        return False
    after = after.strip(" ,")
    return (
        not after
        or _SENTENCE.match(after) is not None
        or after.startswith("**")
        or _LABEL_DASH.match(f" {after}") is not None
    )


def _way_in_sentence(before: str) -> tuple[KeywordWay, str | None]:
    """Return the way of a keyword inside a sentence, and an unreviewed phrase."""
    clause = _clause(before)
    mention = _HAS_WITH.search(clause) is not None or (
        _CONDITION.match(clause) is not None and _GRANT.search(clause) is None
    )
    if not mention:
        return KeywordWay.CONDITIONAL, None
    reviewed = _reviewed(clause)
    if reviewed is None:
        return KeywordWay.CONDITIONAL, clause
    return reviewed, None


def _occurrences(text: str) -> Iterator[_Occurrence]:
    """Yield every keyword occurrence of a textbox with its way."""
    own_text = _REMINDER.sub(" ", text)
    for paragraph in _PARAGRAPH.split(own_text):
        first = _BOLD.match(paragraph.lstrip())
        ability = (
            first is not None
            and to_slug(first[1]) in NON_KEYWORDS
            and _LABEL_DASH.match(paragraph.lstrip()[first.end() :]) is not None
        )
        previous: tuple[int, KeywordWay, str | None] | None = None
        for match in _BOLD.finditer(paragraph):
            parts = [
                part
                for term in bold_terms(match[0])
                for part in split_term(term)
                if part not in NON_KEYWORDS
            ]
            if not parts:
                previous = None
                continue
            before, after = paragraph[: match.start()], paragraph[match.end() :]
            phrase: str | None = None
            if previous is not None and _JOINER.fullmatch(
                paragraph[previous[0] : match.start()]
            ):
                _, way, phrase = previous  # "has **go again** and **piercing 1**"
            elif _is_own(before, after):
                way = KeywordWay.CONDITIONAL if ability else KeywordWay.UNCONDITIONAL
            else:
                way, phrase = _way_in_sentence(before)
            previous = (match.end(), way, phrase)
            for part in parts:
                yield _Occurrence(part, way, phrase and f"{phrase} **{part}**")


def keyword_ways(text: str) -> dict[str, frozenset[KeywordWay]]:
    """Return each keyword of ``text`` with the ways the text has it.

    Keywords are those of ``parse_keywords``; a keyword the text only mentions
    has just ``REFERENCE``. A keyword in an ability's own paragraph
    (``**Instant** -- ...: **Go again**``) is conditional even on its own.
    """
    ways: dict[str, set[KeywordWay]] = {}
    for found in _occurrences(text):
        ways.setdefault(found.keyword, set()).add(found.way)
    return {keyword: frozenset(found) for keyword, found in ways.items()}


def unknown_keyword_phrases(text: str) -> set[str]:
    """Return the mentions of a keyword in ``text`` no reviewed phrase decides.

    Each is the clause plus the keyword (``"whenever you **boost**"``); such a
    keyword counts as conditional until the phrase is reviewed (owner
    decision).
    """
    return {found.phrase for found in _occurrences(text) if found.phrase}
