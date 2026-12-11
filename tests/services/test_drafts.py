"""Tests of the drafts store: ids, expiry since last use and capacity."""

import threading
import time

import pytest

from fab_sideboard_companion.services.drafts import DraftNotFoundError, DraftStore


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def store(clock: _Clock) -> DraftStore:
    return DraftStore(lifetime=100, capacity=3, clock=clock)


def test_draft_round_trip(store: DraftStore) -> None:
    first = store.add("one")
    second = store.add("two")
    assert first != second
    assert store.get(first, str) == "one"
    assert store.get(second, str) == "two"


def test_replace_keeps_the_id(store: DraftStore) -> None:
    draft_id = store.add("one")
    store.replace(draft_id, "changed")
    assert store.get(draft_id, str) == "changed"


def test_removed_draft_is_gone(store: DraftStore) -> None:
    draft_id = store.add("one")
    store.remove(draft_id)
    store.remove(draft_id)  # unknown: no error
    with pytest.raises(DraftNotFoundError):
        store.get(draft_id, str)
    with pytest.raises(DraftNotFoundError):
        store.replace(draft_id, "again")


def test_draft_expires_after_its_last_use(store: DraftStore, clock: _Clock) -> None:
    draft_id = store.add("one")
    clock.now = 99
    assert store.get(draft_id, str) == "one"
    clock.now = 199
    with pytest.raises(DraftNotFoundError):
        store.get(draft_id, str)


def test_get_refreshes_the_expiry(store: DraftStore, clock: _Clock) -> None:
    kept = store.add("kept")
    left = store.add("left")
    clock.now = 60
    store.get(kept, str)
    clock.now = 120
    assert store.get(kept, str) == "kept"
    with pytest.raises(DraftNotFoundError):
        store.get(left, str)


def test_oldest_draft_makes_room(store: DraftStore, clock: _Clock) -> None:
    ids = []
    for value in ("a", "b", "c"):
        ids.append(store.add(value))
        clock.now += 1
    store.get(ids[0], str)  # "b" is now the least recently used
    newest = store.add("d")
    with pytest.raises(DraftNotFoundError):
        store.get(ids[1], str)
    assert [store.get(i, str) for i in (ids[0], ids[2], newest)] == ["a", "c", "d"]


def test_other_type_is_not_found(store: DraftStore) -> None:
    draft_id = store.add("text")
    with pytest.raises(DraftNotFoundError, match="not a int"):
        store.get(draft_id, int)
    assert store.get(draft_id, str) == "text"


def test_update_changes_the_draft_atomically(store: DraftStore) -> None:
    draft_id = store.add(0)
    assert store.update(draft_id, int, lambda n: n + 1) == 1
    with pytest.raises(DraftNotFoundError):
        store.update(draft_id, str, lambda s: s)
    with pytest.raises(ZeroDivisionError):
        store.update(draft_id, int, lambda n: n // 0)
    assert store.get(draft_id, int) == 1


def test_parallel_updates_all_land() -> None:
    store = DraftStore()
    draft_id = store.add(0)
    barrier = threading.Barrier(8)

    def slow_increment(n: int) -> int:
        time.sleep(0.01)  # a read-modify-write that loses updates without the lock
        return n + 1

    def go() -> None:
        barrier.wait()
        store.update(draft_id, int, slow_increment)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert store.get(draft_id, int) == 8


def test_update_can_drop_the_draft_in_the_same_step(store: DraftStore) -> None:
    draft_id = store.add(1)
    assert store.update(draft_id, int, lambda n: n - 1, drop_if=lambda n: n == 0) == 0
    with pytest.raises(DraftNotFoundError):
        store.get(draft_id, int)
