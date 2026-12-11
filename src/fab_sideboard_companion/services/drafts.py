"""Imports and edits in progress, by id: what Streamlit's session state held.

In memory only: one process holds them and a restart loses them. Values are
the library's frozen data (``ParsedExports``, ``StagedSync``,
``StagedChange``), never ``Deck`` rows. A draft lives ``LIFETIME`` seconds
since its last use; at most ``CAPACITY`` are kept, the least recently used
goes first. Expired drafts are dropped on every call (no background thread).
"""

import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

LIFETIME = 24 * 60 * 60.0
CAPACITY = 50


class DraftNotFoundError(LookupError):
    """No draft of that type has the id: unknown, expired or removed."""


@dataclass
class _Entry:
    value: object
    used: float


class DraftStore:
    """The drafts of this process, safe to use from several threads."""

    def __init__(
        self,
        lifetime: float = LIFETIME,
        capacity: int = CAPACITY,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Keep drafts ``lifetime`` seconds since their last use, at most ``capacity``."""
        self._lifetime = lifetime
        self._capacity = capacity
        self._clock = clock
        self._lock = threading.Lock()
        # Least recently used first: the order of use is the order of expiry.
        self._entries: OrderedDict[str, _Entry] = OrderedDict()

    def _drop_expired(self, now: float) -> None:
        while self._entries:
            oldest = next(iter(self._entries.values()))
            if now - oldest.used < self._lifetime:
                return
            self._entries.popitem(last=False)

    def _entry(self, draft_id: str, now: float) -> _Entry:
        self._drop_expired(now)
        entry = self._entries.get(draft_id)
        if entry is None:
            msg = f"No draft has the id {draft_id!r} (it may have expired)."
            raise DraftNotFoundError(msg)
        entry.used = now
        self._entries.move_to_end(draft_id)
        return entry

    def add(self, value: object) -> str:
        """Keep ``value`` as a new draft; return its id."""
        with self._lock:
            now = self._clock()
            self._drop_expired(now)
            while len(self._entries) >= self._capacity:
                self._entries.popitem(last=False)
            draft_id = secrets.token_urlsafe(16)
            self._entries[draft_id] = _Entry(value, now)
            return draft_id

    def get[T](self, draft_id: str, kind: type[T]) -> T:
        """Return the draft, which must be a ``kind``; its lifetime starts again.

        Raises:
            DraftNotFoundError: no draft of that type has the id.

        """
        with self._lock:
            value = self._entry(draft_id, self._clock()).value
        if not isinstance(value, kind):
            msg = f"The draft {draft_id!r} is not a {kind.__name__}."
            raise DraftNotFoundError(msg)
        return value

    def replace(self, draft_id: str, value: object) -> None:
        """Put ``value`` in place of the draft, under the same id.

        Raises:
            DraftNotFoundError: no draft has the id.

        """
        with self._lock:
            self._entry(draft_id, self._clock()).value = value

    def update[T](
        self,
        draft_id: str,
        kind: type[T],
        change: Callable[[T], T],
        drop_if: Callable[[T], bool] | None = None,
    ) -> T:
        """Replace the draft by ``change`` of it, atomically; return the new value.

        ``change`` runs under the store's lock, so two updates of one draft
        never lose one another (keep it quick). If it raises, nothing changes.
        When ``drop_if`` says so of the new value, the draft is removed in the
        same step.

        Raises:
            DraftNotFoundError: no draft of that type has the id.

        """
        with self._lock:
            entry = self._entry(draft_id, self._clock())
            if not isinstance(entry.value, kind):
                msg = f"The draft {draft_id!r} is not a {kind.__name__}."
                raise DraftNotFoundError(msg)
            entry.value = change(entry.value)
            if drop_if is not None and drop_if(entry.value):
                self._entries.pop(draft_id, None)
            return entry.value

    def remove(self, draft_id: str) -> None:
        """Forget the draft; an unknown id is no error."""
        with self._lock:
            self._entries.pop(draft_id, None)
