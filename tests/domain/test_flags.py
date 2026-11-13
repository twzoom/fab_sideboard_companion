"""Tests for the flag model."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import FlagLevel, Pitch
from fab_sideboard_companion.domain.flags import Flag, FlagSet, fingerprint_of

RED = CardKey("Wounding Blow", Pitch.RED)
BLUE = CardKey("Wounding Blow", Pitch.BLUE)


def _flag(level: FlagLevel, code: str = "x") -> Flag:
    return Flag.create(level, code, "msg", "subj")


def test_fingerprint_stable_and_condition_sensitive() -> None:
    cond = {"cards": {RED, BLUE}, "count": 4}
    a = Flag.create(FlagLevel.WARNING, "stacking", "one", "s", condition=cond)
    b = Flag.create(
        FlagLevel.WARNING,
        "stacking",
        "reworded",
        "s",
        condition={"count": 4, "cards": {BLUE, RED}},
    )
    c = Flag.create(
        FlagLevel.WARNING, "stacking", "one", "s", condition={**cond, "count": 5}
    )
    assert a.fingerprint == b.fingerprint
    assert a.fingerprint != c.fingerprint
    assert a.fingerprint != fingerprint_of("other", cond)
    assert fingerprint_of("stacking", {"rules": ("r1", "r2")}) == (
        "a568794fd73c818b8ba998a748f1eeec54e4d1c912cecd8156c58a060af942e0"
    )


def test_sequences_are_ordered_and_floats_rejected() -> None:
    assert fingerprint_of("c", [1, 2]) != fingerprint_of("c", [2, 1])
    assert fingerprint_of("c", condition=True) != fingerprint_of("c", 1)
    with pytest.raises(TypeError):
        fingerprint_of("c", 1.5)


def test_blocking_errors_always_warnings_unless_acked_info_never() -> None:
    err = _flag(FlagLevel.ERROR, "e")
    warn = _flag(FlagLevel.WARNING, "w")
    info = _flag(FlagLevel.INFO, "i")
    flags = FlagSet([info, warn, err, err])
    assert len(flags) == 3
    assert flags.errors == (err,)
    assert flags.warnings == (warn,)
    assert flags.infos == (info,)
    assert set(flags.blocking()) == {err, warn}
    assert flags.blocking([warn.fingerprint]) == (err,)
    assert flags.blocking([err.fingerprint, warn.fingerprint]) == (err,)


def test_flagset_value_semantics() -> None:
    a, b = _flag(FlagLevel.INFO, "a"), _flag(FlagLevel.INFO, "b")
    assert FlagSet([a, b]) == FlagSet([b, a])
    assert hash(FlagSet([a])) == hash(FlagSet([a]))
    assert FlagSet([a]) | FlagSet([b]) == FlagSet([a, b])
    assert a in FlagSet([a])
    assert FlagSet() != 1
    assert "FlagSet" in repr(FlagSet([a]))


def test_blocking_rejects_bare_string() -> None:
    """A str would match fingerprints by substring, so it is refused."""
    warn = _flag(FlagLevel.WARNING, "w")
    with pytest.raises(TypeError, match="not a str"):
        FlagSet([warn]).blocking(f"zz{warn.fingerprint}zz")


_KEYS = st.builds(
    CardKey,
    st.text(alphabet="abcXYZ", min_size=1, max_size=8),
    st.sampled_from([Pitch.RED, Pitch.YELLOW, Pitch.BLUE]),
)


@given(
    st.lists(_KEYS, unique=True, max_size=8).flatmap(
        lambda ks: st.tuples(st.just(ks), st.permutations(ks))
    )
)
def test_fingerprint_ignores_order_of_sets_and_mappings(
    pair: tuple[list[CardKey], list[CardKey]],
) -> None:
    """Shuffled card keys give the same fingerprint as sets and as mappings."""
    keys, shuffled = pair
    assert fingerprint_of("c", set(keys)) == fingerprint_of("c", frozenset(shuffled))
    assert fingerprint_of("c", dict.fromkeys(keys, 1)) == fingerprint_of(
        "c", dict.fromkeys(shuffled, 1)
    )


def test_fingerprint_separates_pitch_and_types() -> None:
    """Pitch and type tags keep otherwise similar conditions apart."""
    assert fingerprint_of("c", RED) != fingerprint_of("c", BLUE)
    assert fingerprint_of("c", {1, 2}) != fingerprint_of("c", [1, 2])
    assert fingerprint_of("c", Pitch.RED) != fingerprint_of("c", 1)
    assert fingerprint_of("c", FlagLevel.INFO) != fingerprint_of("c", "info")
    assert fingerprint_of("c", CardKey("A", Pitch.RED)) != fingerprint_of("c", ("A", 1))


def test_golden_fingerprint_with_card_key_and_enum() -> None:
    """Pin the CardKey and enum encodings; acknowledgments persist these."""
    condition = {"card": CardKey("A", Pitch.RED), "level": FlagLevel.INFO}
    assert fingerprint_of("stacking", condition) == (
        "3ade962d0fbcbd8d5fd5c714d6b10e9a9320c5e78c2891fa983b91b77e91ae0b"
    )
