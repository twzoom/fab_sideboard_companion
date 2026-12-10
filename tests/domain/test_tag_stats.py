"""Tests for the statistic tag list: labels, offered tags and list edits."""

from typing import Any, cast

import pytest

from fab_sideboard_companion.domain.tag_stats import (
    TOTAL_KEYWORDS,
    TOTAL_STATS,
    add_stat,
    check_stat_tags,
    is_offered_stat,
    is_role_stat,
    is_total_stat,
    move_stat,
    prune_stats,
    remove_stat,
    rename_stat,
    stat_label,
    tag_label,
)


@pytest.mark.parametrize(
    ("tag", "label"),
    [
        ("pitch:1", "red"),
        ("pitch:2", "yellow"),
        ("pitch:3", "blue"),
        ("pitch:4", "purple"),
        ("pitch:0", "no pitch"),
        ("pitch:9", "pitch 9"),
        ("cost:0", "cost 0"),
        ("power:6", "power 6"),
        ("defense:3", "defense 3"),
        ("defense:none", "no defense"),
        ("type:attack", "attack"),
        ("type:attack-reaction", "attack reaction"),
        ("class:ninja", "ninja"),
        ("talent:draconic", "draconic"),
        ("type:demi-hero", "Demi-Hero"),
        ("type:off-hand", "off-hand"),
        ("kw:go-again", "go again"),
        ("kw:ward-x", "ward X"),
        ("kw:arcane-barrier", "arcane barrier"),
        ("kw:spellvoid", "spellvoid"),
        ("core", "core"),
        ("Anti-Aggro x", "Anti-Aggro x"),
    ],
)
def test_stat_label(tag: str, label: str) -> None:
    assert stat_label(tag) == label


def test_total_stats() -> None:
    assert {"arcane-barrier", "spellvoid"} == TOTAL_KEYWORDS
    assert {"kw:arcane-barrier", "kw:spellvoid"} == TOTAL_STATS
    assert all(is_total_stat(tag) for tag in TOTAL_STATS)
    assert not is_total_stat("kw:ward")


@pytest.mark.parametrize(
    ("tag", "offered"),
    [
        ("kw:arcane-barrier-1", False),
        ("kw:arcane-barrier-x", False),
        ("kw:spellvoid-2", False),
        ("kw:spellvoid-x", False),
        ("kw:arcane-barrier", True),
        ("kw:spellvoid", True),
        ("kw:ward-x", True),
        ("kw:opt-2", True),
        ("core", True),
        ("anti-aggro", True),
    ],
)
def test_numbered_total_forms_not_offered(tag: str, *, offered: bool) -> None:
    assert is_offered_stat(tag) is offered


def test_is_role_stat() -> None:
    assert is_role_stat("anti-aggro")
    assert not is_role_stat("core")
    assert not is_role_stat("pitch:1")
    assert not is_role_stat("kw:go-again")


def test_check_stat_tags_trims() -> None:
    assert check_stat_tags([" core ", "slow"]) == ("core", "slow")
    assert check_stat_tags([]) == ()


@pytest.mark.parametrize(
    ("tags", "match"),
    [(["core", "  "], "blank"), (["slow", " slow "], "listed twice")],
)
def test_check_stat_tags_refuses_blank_and_dupes(tags: list[str], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        check_stat_tags(tags)


def test_check_stat_tags_refuses_non_str() -> None:
    with pytest.raises(TypeError, match="must be a str"):
        check_stat_tags(cast("Any", [1]))


def test_check_stat_tags_refuses_numbered_total_form() -> None:
    with pytest.raises(ValueError, match="kw:spellvoid-1"):
        check_stat_tags(["core", "kw:spellvoid-1"])


def test_add_move_remove_keep_order() -> None:
    tags = add_stat(add_stat(add_stat((), "core"), "pitch:3"), "slow")
    assert tags == ("core", "pitch:3", "slow")
    assert move_stat(tags, "slow", 0) == ("slow", "core", "pitch:3")
    assert move_stat(tags, "core", 2) == ("pitch:3", "slow", "core")
    assert remove_stat(tags, "pitch:3") == ("core", "slow")
    assert remove_stat(tags, "absent") == tags
    with pytest.raises(ValueError, match="listed twice"):
        add_stat(tags, "core")
    with pytest.raises(ValueError, match="not offered"):
        add_stat(tags, "kw:arcane-barrier-1")
    with pytest.raises(ValueError, match="not in the statistic list"):
        move_stat(tags, "absent", 0)
    for index in (-1, 3):
        with pytest.raises(IndexError):
            move_stat(tags, "core", index)


def test_rename_keeps_position() -> None:
    tags = ("core", "slow", "pitch:3")
    assert rename_stat(tags, "slow", "late") == ("core", "late", "pitch:3")
    assert rename_stat(tags, "absent", "late") == tags


def test_prune_drops_only_unused_roles() -> None:
    tags = ("slow", "kw:go-again", "gone", "core", "finisher")
    assert prune_stats(tags, frozenset({"slow", "finisher"})) == (
        "slow",
        "kw:go-again",
        "core",
        "finisher",
    )
    assert prune_stats(tags, frozenset()) == ("kw:go-again", "core")


@pytest.mark.parametrize(
    ("tag", "label"),
    [
        ("kw-unconditional:go-again", "go again (unconditional)"),
        ("kw-conditional:arcane-barrier", "arcane barrier (conditional)"),
    ],
)
def test_stat_label_keyword_ways(tag: str, label: str) -> None:
    assert stat_label(tag) == label


@pytest.mark.parametrize(
    ("tag", "label"),
    [
        ("token-makes:gold", "makes gold"),
        ("token-uses:gold", "uses gold"),
        ("token-uses:gate-to-iarathael", "uses gate to iarathael"),
    ],
)
def test_token_labels(tag: str, label: str) -> None:
    assert stat_label(tag) == label


def test_tag_label_role_clash() -> None:
    assert tag_label("pitch:1") == "red"
    assert tag_label("pitch:1", {"red", "slow"}) == "red (pitch:1)"
    assert tag_label("red", {"red"}) == "red"
    assert tag_label("core", {"core"}) == "core"
