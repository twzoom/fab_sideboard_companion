"""Tests for the Tags tab's pure builders (``services/views/tag_views.py``)."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.rules import GENERAL, Condition, Rule
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.services.views import tag_views
from tests.factories import cut_tag, put, put_tag, tag_swap

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.database import CardDatabase

HERO = CardKey("Dorinthea Ironsong")
SINK = CardKey("Sink Below", Pitch.RED)
STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)
BLOOD = CardKey("Blood on Her Hands", Pitch.YELLOW)
TALISHAR = CardKey("Talishar, the Lost Prince")
PARRY = CardKey("Parry Blade")
HEAD = CardKey("Teklo Base Head")
LEVIA = CardKey("Levia, Redeemed")
RULE_ID = "01968a2e-4c1d-7a3b-9f00-0123456789aa"


def decklist(db: CardDatabase) -> DeckList:
    return DeckList(
        HERO,
        db,
        main={SINK: 2, STEELBLADE: 2},
        default_loadout={TALISHAR: 1, HEAD: 1},
        side_cards={BLOOD: 2, SINK: 1},
        side_equipment={PARRY: 1},
        demi_heroes={LEVIA: 1},
    )


def inferred(db: CardDatabase, dl: DeckList) -> dict[CardKey, frozenset[str]]:
    return {key: inferred_tags(db.get(key)) for key in dl.card_keys}


def test_rows_order_counts_and_no_demi_hero_row(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = DeckTags().add_role_tag(SINK, "slow").lock(HEAD)
    rows = tag_views.card_tag_rows(dl, tags, inferred(db, dl))
    # main deck cards, main equipment, side-only cards, side-only equipment
    assert [r.key for r in rows] == [STEELBLADE, SINK, TALISHAR, HEAD, BLOOD, PARRY]
    by_key = {r.key: r for r in rows}
    assert (by_key[SINK].main, by_key[SINK].side) == (2, 1)  # one row for both zones
    assert (by_key[TALISHAR].main, by_key[TALISHAR].side) == (1, 0)
    assert (by_key[PARRY].main, by_key[PARRY].side) == (0, 1)
    assert by_key[SINK].roles == ("slow",)
    assert by_key[HEAD].core
    assert "pitch:1" in by_key[SINK].inferred


def test_ranking_options_and_labels(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = DeckTags().add_role_tag(SINK, "slow").add_role_tag(BLOOD, "slow").lock(HEAD)
    tags = tags.add_role_tag(STEELBLADE, "Anti").sync_rankings(inferred(db, dl))
    options = tag_views.ranking_options(tags)
    assert [o.tag for o in options][:3] == ["core", "Anti", "slow"]
    assert [o.kind for o in options][:3] == ["lock", "role", "role"]
    assert options[0].label == "core · lock · 1 card"
    assert options[2].label == "slow · role · 2 cards"
    inferred_tag_names = [o.tag for o in options[3:]]
    assert all(o.kind == "inferred" for o in options[3:])
    prefixes = [t.partition(":")[0] for t in inferred_tag_names]
    order = [
        *("pitch", "cost", "power", "defense", "type", "class", "talent"),
        *("kw", "kw-unconditional", "kw-conditional"),
    ]
    assert prefixes == sorted(prefixes, key=order.index)
    within = [t for t in inferred_tag_names if t.startswith("pitch:")]
    assert within == sorted(within)


def test_ranking_rows_include_demi_heroes_and_locks(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = DeckTags().add_role_tag(LEVIA, "flip").add_role_tag(SINK, "flip").lock(SINK)
    tags = tags.sync_rankings(inferred(db, dl))
    rows = tag_views.ranking_rows("flip", dl, tags)
    assert [(r.position, r.key) for r in rows] == [(1, LEVIA), (2, SINK)]
    assert (rows[1].main, rows[1].side, rows[1].locked) == (2, 1, True)
    assert (rows[0].main, rows[0].side, rows[0].locked) == (None, 1, False)


def test_used_by_text() -> None:
    swap = Rule(
        id=RULE_ID,
        name="Anti-aggro",
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(
            cut_tag("slow"),
            put_tag("fast"),
        ),
        priority=0,
    )
    plain = swap.replace(
        id="01968a2e-4c1d-7a3b-9f00-0123456789ab",
        name=None,
        lines=(put(SINK),),
    )
    rules = (swap, plain)
    assert tag_views.used_by(rules, "slow") == ("Anti-aggro",)
    assert tag_views.used_by(rules, "fast") == ("Anti-aggro",)
    assert tag_views.used_by_text(tag_views.used_by(rules, "slow")) == (
        'Used by: "Anti-aggro"'
    )
    assert tag_views.used_by_text(tag_views.used_by(rules, "other")) == (
        "Not used by a rule"
    )


def test_opponent_section_order_options_and_used_by(db: CardDatabase) -> None:
    kayo, bolfar = CardKey("Kayo, Armed and Dangerous"), CardKey("Bolfar, Bear Hands")
    tags = (
        DeckTags()
        .add_opponent_tag(kayo, "aggro")
        .add_opponent_tag(bolfar, "aggro")
        .add_opponent_tag(bolfar, "Zeta")
        .add_opponent_tag(HERO, "alpha")
    )
    rule = Rule(
        id=RULE_ID,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro", "Zeta"})),
        lines=(put(SINK),),
        priority=0,
    )
    section = tag_views.opponent_section(
        tags, ["Legal Hero", "Kayo, Armed and Dangerous"], [rule]
    )
    assert [t.tag for t in section.tags] == [
        "Go first",
        "Go second",
        "aggro",
        "alpha",
        "Zeta",
    ]
    assert section.tags[0].used_text == "sets turn order · not used by a rule"
    own = section.tags[2:]
    aggro = own[0]
    assert aggro.heroes == ("Bolfar, Bear Hands", "Kayo, Armed and Dangerous")
    assert [t.used_text for t in own] == [
        "used by 1 rule",
        "not used by a rule",
        "used by 1 rule",
    ]
    # legal heroes plus every tagged one (Bolfar and Dorinthea are not "legal" here)
    assert section.hero_options == (
        "Bolfar, Bear Hands",
        "Dorinthea Ironsong",
        "Kayo, Armed and Dangerous",
        "Legal Hero",
    )


def test_inferred_tags_read_as_labels(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = DeckTags().add_role_tag(SINK, "red").sync_rankings(inferred(db, dl))
    by_tag = {o.tag: o for o in tag_views.ranking_options(tags)}
    assert by_tag["red"].label.startswith("red · role · ")
    assert by_tag["pitch:1"].label.startswith("red (pitch:1) · inferred · ")
    assert by_tag["cost:0"].label.startswith("cost 0 · inferred · ")
    made_up = frozenset(
        {
            "kw-conditional:go-again", "kw:ward", "kw-unconditional:ward",
            "kw:go-again", "type:attack", "cost:2", "pitch:1", "kw:ward-1",
            "kw-unconditional:go-again", "type:action",
        }
    )  # fmt: skip
    rows = tag_views.card_tag_rows(dl, tags, {SINK: made_up})
    sink = next(row for row in rows if row.key == SINK).inferred
    # PREFIXES order, then by label within a prefix
    assert sink == (
        "pitch:1", "cost:2", "type:action", "type:attack", "kw:go-again",
        "kw:ward", "kw:ward-1", "kw-unconditional:go-again",
        "kw-unconditional:ward", "kw-conditional:go-again",
    )  # fmt: skip


def test_used_by_labels_tags_against_role_names() -> None:
    rule = Rule(
        id=RULE_ID,
        scope=GENERAL,
        condition=Condition(opponent_tags=frozenset({"aggro"})),
        lines=(*tag_swap("red", "pitch:1", 1),),
        priority=0,
    )
    assert tag_views.used_by([rule], "pitch:1", {"red"}) == (
        "-1 tagged red, +1 tagged red (pitch:1)",
    )
