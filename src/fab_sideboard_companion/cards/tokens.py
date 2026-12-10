"""Tokens a card's text makes or uses (owner decisions).

A token is a card data entry whose type line has ``Token``; ``map_cards`` finds
them (``mapping.token_names``). A card's text **makes** a token when a making
phrase covers the token's name; every other mention **uses** it (destroy,
control checks, counts, wager, steal, give, tap, transform from). Whose token
it is doesn't matter: making a token for an opponent is making it. Making
phrases, within one sentence (text between ``.``, ``!``, ``?`` and line
breaks; ``;`` does not end it):

* ``create``/``creates``: every name after the verb up to the sentence end,
  except after a sub-phrase start (``_SCOPE_END``: ``for each``, ``equal
  to``, ``if``, ``then``, ...). Not a making phrase when the text since the last
  comma makes it a trigger or condition about creating (``_TRIGGER``:
  ``Whenever you create``, ``If you would create``, ``the first time ... you
  create``) or the verb is ``created``.
* ``create that token``, ``that many`` or ``N more``: the names of this and the
  previous sentence (``choose Frailty, Inertia, or Bloodrot Pox ... and create
  that token``, ``if you control a Might token, create 3 more``).
* ``repeat for <list>`` in or right after a sentence with a making create.
* ``equip ... <name> token``, ``counts as a <name>`` and ``transform ... into
  <name>`` (the names after ``into``; names before it are used).

Names match case-sensitively on word boundaries, with an optional plural
``s``; a token named like one of its own type words (Ash) also matches in
lowercase (``transform target ash``). A name inside a bold run is a keyword,
not a token (``**Lightning Flow**``). Reminder text is not the card's own.
"""

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import to_slug

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

_BOLD = re.compile(r"\*\*.*?\*\*", re.DOTALL)
_REMINDER = re.compile(r"_\(.*?\)_", re.DOTALL)
_SENTENCE = re.compile(r"[^.!?\n]+|[.!?\n]+")
type Span = tuple[int, int]

_PUNCTUATION = re.compile(r"[^\w\s-]")
_CREATE = re.compile(r"\b(?:create|creates)\b", re.IGNORECASE)
_REFERRING = re.compile(
    r"\s*(?:that|those|the|twice|\d+|x|one|two|three)\b", re.IGNORECASE
)
"""The start of a create's object that may refer back (``that token``, ``3 more``)."""
_TRIGGER = re.compile(
    r"\b(?:would|whenever)\b|\b(?:if|when|time)\b.*\b(?:you|they)\s*$"
)
"""Text since the last comma before ``create`` that makes it about creating."""
_SCOPE_END = re.compile(
    r"\b(?:for each|equal to|if|unless|where|while|then|except)\b", re.IGNORECASE
)
_REPEAT = re.compile(r"\brepeat for\b", re.IGNORECASE)
_EQUIP = re.compile(r"\bequips?\b[^.]*?\btokens?\b", re.IGNORECASE)
_COUNTS_AS = re.compile(r"\bcounts as an? ", re.IGNORECASE)
_TRANSFORM_INTO = re.compile(r"\btransform\b.*?\binto\b", re.IGNORECASE)


def token_slug(name: str) -> str:
    """Return a token's tag slug: punctuation dropped (``gate-to-iarathael``)."""
    return to_slug(_PUNCTUATION.sub("", name))


@dataclass(frozen=True)
class TokenNames:
    """The tokens of the card data, for ``token_ways``.

    ``slugs`` maps every token name to its slug (``token_slug``); the names
    in ``lowercase`` also match in lowercase (a type word of their own, Ash).
    """

    slugs: Mapping[str, str]
    lowercase: frozenset[str] = frozenset()
    _pattern: re.Pattern[str] = field(init=False, repr=False, compare=False)
    _spelled: Mapping[str, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Build the name pattern once."""
        spelled = {name: name for name in self.slugs}
        spelled |= {name.lower(): name for name in self.lowercase}
        names = sorted(spelled, key=len, reverse=True)
        alternatives = "|".join(re.escape(name) for name in names)
        pattern = re.compile(rf"(?<![\w'])(?:{alternatives})(?=s?(?![\w']))")
        object.__setattr__(self, "_pattern", pattern)
        object.__setattr__(self, "_spelled", spelled)

    def mentions(self, text: str) -> list[tuple[int, str]]:
        """Return ``(position, slug)`` of every token name in ``text``."""
        if not self.slugs:
            return []
        return [
            (match.start(), self.slugs[self._spelled[match[0]]])
            for match in self._pattern.finditer(text)
        ]


def _sentences(text: str) -> list[Span]:
    """Return the ``(start, end)`` of every sentence of ``text``."""
    return [m.span() for m in _SENTENCE.finditer(text) if m[0][0] not in ".!?\n"]


def _is_trigger(sentence: str, verb_at: int) -> bool:
    before = sentence[:verb_at].rsplit(",", 1)[-1].lower()
    return _TRIGGER.search(before) is not None


def _create_ranges(
    sentence: str, start: int, previous: Span | None, mentions: Sequence[int]
) -> Iterator[Span]:
    """Yield the absolute ranges the creates of this sentence make.

    ``mentions`` are the absolute positions of token names. A create without
    a name of its own that refers back (``create that token``, ``3 more``,
    ``the 2 tokens``) makes the names of this and the previous sentence,
    unless the sentence is a replacement (``If you would create ...,
    instead create that many plus 1``).
    """
    verbs = list(_CREATE.finditer(sentence))
    triggers = [_is_trigger(sentence, verb.start()) for verb in verbs]
    for verb, trigger in zip(verbs, triggers, strict=True):
        if trigger:
            continue
        rest = sentence[verb.end() :]
        end = _SCOPE_END.search(rest)
        low = start + verb.end()
        high = low + (end.start() if end else len(rest))
        named = any(low <= at < high for at in mentions)
        if not named and not any(triggers) and _REFERRING.match(rest):
            yield start, start + len(sentence)
            if previous is not None:
                yield previous
        else:
            yield low, high


def _making_ranges(text: str, mentions: Sequence[int]) -> list[Span]:
    """Return the ranges of ``text`` that making phrases cover."""
    ranges: list[Span] = []
    previous: Span | None = None
    previous_creates = False
    for start, end in _sentences(text):
        sentence = text[start:end]
        found = list(_create_ranges(sentence, start, previous, mentions))
        ranges += found
        repeat = _REPEAT.search(sentence)
        if repeat and (found or previous_creates):
            ranges.append((start + repeat.end(), end))
        # equip: from the verb to the sentence end; counts as, transform: after it
        ranges += [(start + m.start(), end) for m in _EQUIP.finditer(sentence)]
        for pattern in (_COUNTS_AS, _TRANSFORM_INTO):
            ranges += [(start + m.end(), end) for m in pattern.finditer(sentence)]
        previous, previous_creates = (start, end), bool(found)
    return ranges


def token_ways(
    textbox: str, tokens: TokenNames
) -> tuple[frozenset[str], frozenset[str]]:
    """Return the slugs of the tokens ``textbox`` makes and those it uses.

    A slug is in both when the text makes it and also mentions it otherwise.
    """
    text = _REMINDER.sub(" ", textbox).replace("{br}", "\n").replace("||", "\n")
    bold = [match.span() for match in _BOLD.finditer(text)]
    plain = text.replace("*", " ")
    mentions = [
        (at, slug)
        for at, slug in tokens.mentions(plain)
        if not any(low <= at < high for low, high in bold)
    ]
    making = _making_ranges(plain, [at for at, _ in mentions])
    made: set[str] = set()
    used: set[str] = set()
    for at, slug in mentions:
        (made if any(low <= at < high for low, high in making) else used).add(slug)
    return frozenset(made), frozenset(used)
