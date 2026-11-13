"""Flags raised by validation and resolution, with condition fingerprints.

A flag's fingerprint hashes its *condition* (code plus structured data such as
card keys and counts), never the human message. Acknowledgments store the
fingerprint, so rewording a message keeps an ack alive while a changed condition
(different cards, different counts) invalidates it.
"""

import hashlib
import json
from collections.abc import Collection, Iterable, Iterator, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from enum import Enum

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import FlagLevel

type Json = bool | int | str | list[Json] | None


def _dump(value: Json) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True)


def _canonical(value: object) -> Json:
    """Convert a condition value to a JSON-able structure, deterministically."""
    result: Json
    if isinstance(value, Enum):
        # Before str/int: StrEnum and IntEnum members must not equal their values.
        result = ["enum", type(value).__name__, _canonical(value.value)]
    elif value is None or isinstance(value, (bool, str, int)):
        result = value
    elif isinstance(value, CardKey):
        result = ["card", value.name, int(value.pitch)]
    elif isinstance(value, Mapping):
        items = [[_canonical(k), _canonical(v)] for k, v in value.items()]
        result = ["map", *sorted(items, key=_dump)]
    elif isinstance(value, AbstractSet):
        result = ["set", *sorted((_canonical(v) for v in value), key=_dump)]
    elif isinstance(value, (list, tuple)):
        result = ["seq", *(_canonical(v) for v in value)]
    else:
        msg = f"Unsupported condition value: {value!r}"
        raise TypeError(msg)
    return result


def fingerprint_of(code: str, condition: object = None) -> str:
    """Return the stable sha256 hex digest of a flag code plus its condition.

    Sets and mappings are order-insensitive; lists and tuples keep their order.
    Supported values: None, bool, int, str, enums, ``CardKey`` and nested
    collections of those. Floats are rejected to keep the hash stable.
    """
    payload = _dump([code, _canonical(condition)])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class Flag:
    """One finding on a matchup or deck.

    ``subject`` says what it is about (a card, tag, rule or slot) for display.
    ``fingerprint`` identifies the condition and is what acknowledgments store.
    """

    level: FlagLevel
    code: str
    message: str
    subject: str
    fingerprint: str

    @classmethod
    def create(
        cls,
        level: FlagLevel,
        code: str,
        message: str,
        subject: str,
        *,
        condition: object = None,
    ) -> Flag:
        """Build a flag, computing the fingerprint from ``code`` and ``condition``."""
        return cls(level, code, message, subject, fingerprint_of(code, condition))


_LEVEL_ORDER = {FlagLevel.ERROR: 0, FlagLevel.WARNING: 1, FlagLevel.INFO: 2}


def _sort_key(flag: Flag) -> tuple[int, str, str, str]:
    return (_LEVEL_ORDER[flag.level], flag.code, flag.subject, flag.fingerprint)


class FlagSet:
    """Immutable, hashable collection of flags (duplicates collapse)."""

    __slots__ = ("_flags",)

    def __init__(self, flags: Iterable[Flag] = ()) -> None:
        """Store the flags as a frozenset."""
        self._flags: frozenset[Flag] = frozenset(flags)

    def __iter__(self) -> Iterator[Flag]:
        """Iterate flags in a deterministic order (level, code, subject, print)."""
        return iter(sorted(self._flags, key=_sort_key))

    def __len__(self) -> int:
        """Return the number of distinct flags."""
        return len(self._flags)

    def __contains__(self, item: object) -> bool:
        """Return whether the flag is in the set."""
        return item in self._flags

    def __eq__(self, other: object) -> bool:
        """Compare by contents."""
        if not isinstance(other, FlagSet):
            return NotImplemented
        return self._flags == other._flags

    def __hash__(self) -> int:
        """Hash by contents."""
        return hash(self._flags)

    def __repr__(self) -> str:
        """Return a debug representation."""
        return f"FlagSet({list(self)!r})"

    def __or__(self, other: FlagSet) -> FlagSet:
        """Return the union of two flag sets."""
        return FlagSet(self._flags | other._flags)

    @property
    def errors(self) -> tuple[Flag, ...]:
        """Error flags, in deterministic order."""
        return self._at(FlagLevel.ERROR)

    @property
    def warnings(self) -> tuple[Flag, ...]:
        """Warning flags, in deterministic order."""
        return self._at(FlagLevel.WARNING)

    @property
    def infos(self) -> tuple[Flag, ...]:
        """Info flags, in deterministic order."""
        return self._at(FlagLevel.INFO)

    def blocking(self, acked: Collection[str] = ()) -> tuple[Flag, ...]:
        """Return flags that block Ready.

        Errors always block; warnings block unless their fingerprint is in
        ``acked``; infos never block. A bare string is rejected: it would match
        fingerprints by substring.
        """
        if isinstance(acked, str):
            msg = "acked must be a collection of fingerprints, not a str"
            raise TypeError(msg)
        acked_set = frozenset(acked)
        return self.errors + tuple(
            f for f in self.warnings if f.fingerprint not in acked_set
        )

    def _at(self, level: FlagLevel) -> tuple[Flag, ...]:
        return tuple(f for f in self if f.level is level)
