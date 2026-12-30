"""Tests for the Tags tab's pure builders (``services/views/tag_views.py``)."""

from typing import TYPE_CHECKING

from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Pitch
from fab_sideboard_companion.domain.tag_formula import TagFormula
from fab_sideboard_companion.domain.tags import DeckTags
from fab_sideboard_companion.engine.tags import inferred_tags
from fab_sideboard_companion.services.views import tag_views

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
    rows = tag_views.card_tag_rows(dl, tags)
    # main deck cards, main equipment, side-only cards, side-only equipment
    assert [r.key for r in rows] == [STEELBLADE, SINK, TALISHAR, HEAD, BLOOD, PARRY]
    by_key = {r.key: r for r in rows}
    assert (by_key[SINK].main, by_key[SINK].side) == (2, 1)  # one row for both zones
    assert (by_key[TALISHAR].main, by_key[TALISHAR].side) == (1, 0)
    assert (by_key[PARRY].main, by_key[PARRY].side) == (0, 1)
    assert by_key[SINK].roles == ("slow",)
    assert by_key[HEAD].core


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
        *("kw", "kw-unconditional", "kw-conditional", "card-role"),
    ]
    assert prefixes == sorted(prefixes, key=order.index)
    assert options[-1].label == "defensive (card role) · inferred · 1 card"
    within = [t for t in inferred_tag_names if t.startswith("pitch:")]
    assert within == sorted(within)


def test_combined_tag_shows_missing_tags(db: CardDatabase) -> None:
    dl = decklist(db)
    group = TagFormula(op="any", parts=("slow", "gone"))
    tags = (
        DeckTags()
        .add_role_tag(SINK, "slow")
        .lock(HEAD)
        .set_combined("Slow red", TagFormula(op="all", parts=("pitch:1", group)))
        .set_combined("empty", TagFormula(op="all", parts=("gone",)))
        .sync_rankings(inferred(db, dl))
    )
    view = tag_views.build(dl, tags)
    gone = tag_views.FormulaOption("gone", "role", "gone")
    assert [(c.name, c.missing) for c in view.combined] == [
        ("Slow red", (gone,)),
        ("empty", (gone,)),
    ]
    assert view.combined[0].formula.names() == {"pitch:1", "slow", "gone"}
    assert [row.key for row in view.rankings["Slow red"]] == [SINK]
    assert "empty" not in view.rankings
    assert [(o.tag, o.kind) for o in view.options][:3] == [
        ("core", "lock"),
        ("slow", "role"),
        ("Slow red", "combined"),
    ]
    # Every tag a formula can name: no core, a combined tag without a card too.
    offered = [(o.tag, o.kind) for o in view.formula_options]
    assert offered[:3] == [
        ("slow", "role"),
        ("Slow red", "combined"),
        ("empty", "combined"),
    ]
    assert len(offered) == len(view.options)
    labels = {o.tag: o.label for o in view.formula_options}
    assert labels["pitch:1"] == "red"


def test_ranking_rows_include_demi_heroes_and_locks(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = DeckTags().add_role_tag(LEVIA, "flip").add_role_tag(SINK, "flip").lock(SINK)
    tags = tags.sync_rankings(inferred(db, dl))
    rows = tag_views.ranking_rows("flip", dl, tags)
    assert [r.key for r in rows] == [LEVIA, SINK]
    assert (rows[1].main, rows[1].side, rows[1].locked) == (2, 1, True)
    assert (rows[0].main, rows[0].side, rows[0].locked) == (None, 1, False)


def test_inferred_tags_read_as_labels(db: CardDatabase) -> None:
    dl = decklist(db)
    tags = DeckTags().add_role_tag(SINK, "red").sync_rankings(inferred(db, dl))
    by_tag = {o.tag: o for o in tag_views.ranking_options(tags)}
    assert by_tag["red"].label.startswith("red · role · ")
    assert by_tag["pitch:1"].label.startswith("red (pitch:1) · inferred · ")
    assert by_tag["cost:0"].label.startswith("cost 0 · inferred · ")
