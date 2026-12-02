"""Tests for the legality rules (policy lists, rarities, release dates)."""

import datetime as dt
import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import (
    DEFAULT_DATA_DIR,
    LEGALITY_FILE,
    CardDatabase,
)
from fab_sideboard_companion.cards.legality import (
    KNOWN_RARITIES,
    NOT_LEGAL_CARDS,
    NOT_LEGAL_HERO_TYPES,
    PAGE_NAME_ALIASES,
    CardFacts,
    CardLegality,
    LegalityData,
    LegalityError,
    combine,
    decide,
    dump_legality_data,
    load_legality_data,
    parse_legality_data,
    release_date,
)
from fab_sideboard_companion.cards.policy import PolicyLists
from fab_sideboard_companion.cards.review import UnreviewedTerms
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format, Pitch
from tests.factories import warn_unreviewed

if TYPE_CHECKING:
    from fab_sideboard_companion.cards.schema import RawCard

SAMPLE = Path(__file__).parents[1] / "fixtures" / "legality_sample.json"
DAY = dt.date(2025, 1, 31)
LATER = dt.date(2027, 2, 12)
CURLY = "\N{RIGHT SINGLE QUOTATION MARK}"


def _fact(
    name: str,
    pitch: Pitch = Pitch.WHITE,
    *,
    rarity: str = "common",
    kind: str = "card",
    products: tuple[str, ...] = ("Set",),
) -> CardFacts:
    """Facts of a card; ``kind`` is ``card``, ``hero`` or ``young`` (hero)."""
    return CardFacts(
        card_id=f"{name}-{int(pitch)}",
        key=CardKey(name, pitch),
        hero=kind != "card",
        young=kind == "young",
        rarities=frozenset({rarity}),
        products=frozenset(products),
    )


def _typed(fact: CardFacts, *types: str) -> CardFacts:
    """Return ``fact`` with these type slugs."""
    return replace(fact, types=frozenset(types))


def _data(**policy: object) -> LegalityData:
    lists = {
        "special_use_promos": [],
        "living_legends": [],
        "cc_banned": [],
        "benched": [],
        "sage_banned": [],
        "ll_banned": [],
        "ll_restricted": [],
    } | policy
    content = {
        "policy": lists,
        "release_dates": {"Set": DAY.isoformat(), "Next Set": LATER.isoformat()},
    }
    return parse_legality_data(json.dumps(content).encode())


FACTS = [
    _fact("Common Card"),
    _fact("Majestic Card", rarity="majestic"),
    _fact("Super Rare Card", rarity="super-rare"),
    _fact("Promo Card", rarity="promo"),
    _fact("Marvel Card", rarity="marvel"),
    _fact("Token Card", rarity="token"),
    _fact("Basic Card", rarity="basic"),
    _fact("Young Hero", rarity="token", kind="young"),
    _fact("Young Hero, the Adult", rarity="majestic", kind="hero"),
    _fact("Retired, Hero", rarity="majestic", kind="hero"),
    _fact("Retired Weapon", rarity="rare"),
    _fact("Promo Hero, Not Legal", rarity="promo", kind="hero"),
    _fact("Ball Lightning", Pitch.RED),
    _fact("Ball Lightning", Pitch.YELLOW),
    _fact("Ball Lightning", Pitch.BLUE),
    _fact("Snapback", rarity="rare"),
    _fact("Fiddler's Green"),
    _fact("Benched", rarity="basic", kind="young"),
    _fact("Benched, Grown Up", rarity="majestic", kind="hero"),
    _fact("Benched Again", rarity="basic", kind="young"),
    replace(_fact("Olé", Pitch.BLUE, rarity="rare"), card_id="ol-3"),
    replace(
        _fact("Olé", Pitch.BLUE, rarity="promo", products=("Next Set",)),
        card_id="ole-3",
    ),
    _fact("New Card", products=("Next Set",)),
    _fact("Reprint", products=("Next Set", "Set")),
]
POLICY = {
    "special_use_promos": ["Promo Card", "Promo Hero, Not Legal"],
    "living_legends": [
        {"hero": "Retired, Hero", "weapons": ["Retired Weapon"]},
        {"hero": "Young Hero, the Adult", "weapons": []},
    ],
    "cc_banned": [{"name": "Ball Lightning", "pitch": 2}, {"name": "Young Hero"}],
    "benched": ["Benched"],
    "sage_banned": [
        {"name": "Ball Lightning"},
        {"name": f"Fiddler{CURLY}s Green"},
        {"name": "Retired Weapon"},
    ],
}
EXPECTED = {  # card id: (CC, SAGE, Living Legend)
    "Common Card-0": ("legal", "legal", False),
    "Majestic Card-0": ("legal", "not legal", False),
    "Super Rare Card-0": ("legal", "not legal", False),  # owner: SR is not rare
    "Promo Card-0": ("not legal", "not legal", False),  # special use promo
    "Marvel Card-0": ("legal", "not legal", False),
    "Token Card-0": ("legal", "legal", False),
    "Basic Card-0": ("legal", "legal", False),
    "Young Hero-0": ("not legal", "legal", False),  # CC ban on a young hero
    "Young Hero, the Adult-0": ("not legal", "not legal", True),
    "Retired, Hero-0": ("not legal", "not legal", True),
    "Retired Weapon-0": ("not legal", "banned", False),
    "Promo Hero, Not Legal-0": ("not legal", "not legal", False),
    "Ball Lightning-1": ("legal", "banned", False),
    "Ball Lightning-2": ("banned", "banned", False),  # "(Yellow)": one pitch
    "Ball Lightning-3": ("legal", "banned", False),
    "Snapback-0": ("legal", "legal", False),
    "Fiddler's Green-0": ("legal", "banned", False),  # curly apostrophe
    "Benched-0": ("not legal", "banned", False),
    "Benched, Grown Up-0": ("legal", "not legal", False),
    "Benched Again-0": ("not legal", "legal", False),
    "ol-3": ("legal", "legal", False),  # Olé's two ids pool their printings
    "ole-3": ("legal", "legal", False),
    "New Card-0": ("legal", "legal", False),
    "Reprint-0": ("legal", "legal", False),
}


def test_cc_sage_rules() -> None:
    """CC and SAGE status, Living Legends and release dates per card id."""
    result = decide(FACTS, _data(**POLICY))
    actual = {
        card_id: (legality.cc, legality.sage, legality.living_legend)
        for card_id, legality in result.items()
    }
    assert actual == EXPECTED
    assert result["Common Card-0"].release_date == DAY
    assert result["New Card-0"].release_date == LATER  # unreleased: still legal
    assert result["Reprint-0"].release_date == DAY  # the earliest printing
    assert result["ole-3"].release_date == result["ol-3"].release_date == DAY


@pytest.mark.parametrize(
    ("card_id", "expected"),
    [
        ("Common Card-0", "legal"),
        ("Majestic Card-0", "legal"),  # rarity doesn't matter
        ("Young Hero-0", "not legal"),
        ("Benched-0", "not legal"),  # young hero
        ("Promo Card-0", "not legal"),
        ("Promo Hero, Not Legal-0", "not legal"),
        ("Retired, Hero-0", "legal"),  # Living Legend hero
        ("Retired Weapon-0", "legal"),  # its signature weapon
        ("Young Hero, the Adult-0", "legal"),
        ("Ball Lightning-2", "legal"),  # the CC and SAGE ban lists don't apply
        ("Benched, Grown Up-0", "legal"),
    ],
)
def test_living_legend_format_rules(card_id: str, expected: str) -> None:
    result = decide(FACTS, _data(**POLICY))
    assert result[card_id].status(Format.LL) == expected


def test_super_rare_with_a_rare_printing_is_sage_legal() -> None:
    fact = CardFacts(
        card_id="x",
        key=CardKey("X"),
        hero=False,
        young=False,
        rarities=frozenset({"super-rare", "rare"}),
        products=frozenset({"Set"}),
    )
    assert decide([fact], _data())["x"].sage == "legal"


def test_new_rarity_is_not_sage_legal_until_reviewed() -> None:
    result = decide(
        [_fact("New Rarity", rarity="zzz-rarity"), _fact("Promo", rarity="promo")],
        _data(),
    )
    assert result["New Rarity-0"].sage == "not legal"
    assert result["Promo-0"].sage == "not legal"


def test_alias_fixes_a_page_typo() -> None:
    facts = [_fact("Briar, Warden of Thorns", rarity="majestic", kind="hero")]
    data = _data(living_legends=[{"hero": "Briar, Warden of Thorn", "weapons": []}])
    assert decide(facts, data)["Briar, Warden of Thorns-0"].living_legend


def test_benched_entry_falls_back_to_the_young_heroes_moniker() -> None:
    facts = [
        _fact("Arakni, Web of Deceit", rarity="basic", kind="young"),
        _fact("Arakni, Huntsman", rarity="majestic", kind="hero"),
    ]
    result = decide(facts, _data(benched=["Arakni"]))
    assert result["Arakni, Web of Deceit-0"].sage == "banned"


@pytest.mark.parametrize(
    ("policy", "message"),
    [
        (
            {"special_use_promos": ["Nope"]},
            r"special use promos page: 'Nope' matches no card \(a typo",
        ),
        (
            {"living_legends": [{"hero": "Nope", "weapons": []}]},
            "Classic Constructed, Living Legend Heroes: 'Nope' matches no card",
        ),
        (
            {"living_legends": [{"hero": "Retired, Hero", "weapons": ["Nope"]}]},
            "Living Legend Heroes: 'Nope' matches no card",
        ),
        (
            {"living_legends": [{"hero": "Common Card", "weapons": []}]},
            "Living Legend Heroes: 'Common Card' is not a hero",
        ),
        (
            {"cc_banned": [{"name": "Nope"}]},
            "Classic Constructed, Banned: 'Nope' matches no card",
        ),
        (
            {"cc_banned": [{"name": "Common Card", "pitch": 1}]},
            "Classic Constructed, Banned: 'Common Card' has no red card",
        ),
        ({"sage_banned": [{"name": "Nope"}]}, "Silver Age, Banned: 'Nope'"),
        ({"ll_banned": [{"name": "Nope"}]}, "Living Legend, Banned: 'Nope'"),
        ({"ll_restricted": [{"name": "Nope"}]}, "Living Legend, Restricted: 'Nope'"),
        (
            {"benched": ["Nope"]},
            "Benched heroes: 'Nope' names no hero card and 0 young heroes",
        ),
        ({"benched": ["Snapback"]}, "Benched heroes: 'Snapback' is not a hero"),
    ],
)
def test_unmatched_names_fail_loudly(policy: dict[str, object], message: str) -> None:
    with pytest.raises(LegalityError, match=message):
        decide(FACTS, _data(**policy))


def test_a_name_matching_several_cards_loosely_fails() -> None:
    facts = [_fact("Bolt'n Shot"), _fact("Boltn Shot")]
    with pytest.raises(LegalityError, match="'BOLTN SHOT' matches several cards"):
        decide(facts, _data(special_use_promos=["BOLTN SHOT"]))


def test_benched_moniker_of_several_young_heroes_fails() -> None:
    facts = [
        _fact("Kano, Young", rarity="basic", kind="young"),
        _fact("Kano, Younger", rarity="basic", kind="young"),
    ]
    with pytest.raises(LegalityError, match="2 young heroes by moniker"):
        decide(facts, _data(benched=["Kano"]))


def test_benched_name_matching_several_cards_fails_with_that_message() -> None:
    """The moniker fallback is only for a name that matches no card."""
    facts = [
        _fact("Bolt'n Shot", rarity="basic", kind="young"),
        _fact("Boltn Shot", rarity="basic", kind="young"),
    ]
    with pytest.raises(LegalityError, match="'BOLTN SHOT' matches several cards"):
        decide(facts, _data(benched=["BOLTN SHOT"]))


def test_benched_exact_name_benches_that_card_only() -> None:
    """Owner 2026-11-17: ``Oscilio`` doesn't bench ``Oscilio, Scion ...``."""
    facts = [
        _fact("Oscilio", rarity="basic", kind="young"),
        _fact("Oscilio, Scion of the Third Age", rarity="basic", kind="young"),
    ]
    result = decide(facts, _data(benched=["Oscilio"]))
    assert result["Oscilio-0"].sage == "banned"
    assert result["Oscilio, Scion of the Third Age-0"].sage == "legal"


def _statuses(facts: list[CardFacts], data: LegalityData) -> dict[str, set[str]]:
    """Return card id -> the set of its statuses over the three formats."""
    return {
        card_id: {found.status(fmt) for fmt in Format}
        for card_id, found in decide(facts, data).items()
    }


def _never_legal_facts(*products: str) -> list[CardFacts]:
    """One common card per ``NOT_LEGAL_CARDS`` entry, at its pitch."""
    return [
        _fact(entry.name, Pitch(entry.pitch or 0), products=products or ("Set",))
        for entry in NOT_LEGAL_CARDS
    ]


def test_pit_fighter_adjudicator_and_merchant_heroes_are_never_legal() -> None:
    """Issue #94: no format, whatever the rarity or youth."""
    excluded = [
        _typed(_fact("Fighter", kind="hero"), "hero", "pit-fighter"),
        _typed(_fact("Judge", kind="hero"), "hero", "adjudicator"),
        _typed(
            _fact("Young Seller", rarity="token", kind="young"),
            "hero",
            "young",
            "merchant",
        ),
        _typed(_fact("Seller", kind="hero"), "hero", "merchant"),
    ]
    others = [
        _typed(_fact("Judge's Brush"), "adjudicator", "weapon"),
        _typed(_fact("Plain", kind="hero"), "hero", "guardian"),
    ]
    result = _statuses(excluded + others, _data())
    for fact in excluded:
        assert result[fact.card_id] == {"not legal"}, fact.key
    assert result["Judge's Brush-0"] == {"legal"}
    plain = decide(others, _data())["Plain-0"]
    assert (plain.cc, plain.sage, plain.ll) == ("legal", "not legal", "legal")


def test_not_legal_cards_are_never_legal() -> None:
    """Issue #94: the listed cards, at their pitch only."""
    facts = _never_legal_facts()
    others = [_fact("Cut to Shreds", Pitch.YELLOW), _fact("Off Cuts", Pitch.RED)]
    result = _statuses(facts + others, _data())
    for fact in facts:
        assert result[fact.card_id] == {"not legal"}, fact.key
    for fact in others:
        assert result[fact.card_id] == {"legal"}, fact.key


def test_not_legal_card_reprint_stays_not_legal() -> None:
    """Owner: a reprint stays excluded until the list in code is edited."""
    first = _never_legal_facts("Set", "Next Set")
    reprints = [replace(fact, card_id=f"{fact.card_id}-re") for fact in first]
    result = _statuses(first + reprints, _data())
    assert all(found == {"not legal"} for found in result.values())


def test_not_legal_entry_without_the_card_is_skipped() -> None:
    assert not {fact.key.name for fact in FACTS} & {e.name for e in NOT_LEGAL_CARDS}
    result = decide([_fact("Common Card")], _data())
    assert {result["Common Card-0"].status(fmt) for fmt in Format} == {"legal"}


def test_not_legal_entry_missing_its_pitch_fails() -> None:
    with pytest.raises(LegalityError, match="'Off Cuts' has no blue card"):
        decide([_fact("Off Cuts", Pitch.RED)], _data())


def test_page_ban_on_a_never_legal_hero_is_not_legal() -> None:
    facts = [_typed(_fact("Fighter", kind="hero"), "hero", "pit-fighter")]
    data = _data(cc_banned=[{"name": "Fighter"}])
    assert decide(facts, data)["Fighter-0"].cc == "not legal"


def _dates(**dates: dt.date | None) -> LegalityData:
    data = _data()
    return data.model_copy(update={"release_dates": dates})


@pytest.mark.parametrize(
    ("dates", "expected"),
    [
        ({"Set": DAY}, DAY),
        ({"Set": None}, None),  # only undated products: unreleased, date unknown
        ({"Set": LATER, "Undated": None, "Later Set": LATER}, LATER),
        ({"Undated": None, "Set": LATER, "Earlier": DAY}, DAY),  # earliest dated
        # Pre-release products don't count while there is anything else ...
        ({"Pre-release - Set": DAY, "Set": LATER}, LATER),
        ({"PRE-RELEASE - Set": DAY, "Undated": None}, DAY),  # ... else they do
        ({"Pre-release - Set": LATER, "Pre-release - Next": DAY}, DAY),
        ({"Judge Pack - Set": DAY, "Set": LATER}, DAY),  # promos count
    ],
)
def test_release_date_from_products(
    dates: dict[str, dt.date | None], expected: dt.date | None
) -> None:
    assert release_date(dates, dates) == expected
    fact = _fact("A", products=tuple(dates))
    assert decide([fact], _dates(**dates))["A-0"].release_date == expected


def test_product_missing_from_the_lists_fails() -> None:
    """Lists built for other card data: every product must be a key."""
    facts = [_fact("A", products=("Set", "Unknown")), _fact("B", products=("Unknown",))]
    with pytest.raises(
        LegalityError,
        match=r"don't know 1 products of the card data .*'Unknown' \(A-0, B-0\)",
    ):
        decide(facts, _data())


def test_combine_keeps_the_earliest_known_date() -> None:
    dated = CardLegality(
        "legal",
        "legal",
        "legal",
        living_legend=False,
        ll_restricted=False,
        release_date=LATER,
    )
    unknown = replace(dated, release_date=None)
    assert combine([unknown, dated]).release_date == LATER
    assert combine([unknown, unknown]).release_date is None


def test_combine_is_the_most_permissive() -> None:
    adult = CardLegality(
        "legal",
        "not legal",
        "not legal",
        living_legend=False,
        ll_restricted=True,
        release_date=DAY,
    )
    young = CardLegality(
        "not legal",
        "banned",
        "banned",
        living_legend=True,
        ll_restricted=False,
        release_date=LATER,
    )
    both = combine([adult, young])
    assert (both.cc, both.sage, both.living_legend) == ("legal", "banned", False)
    assert both.release_date == DAY
    assert combine([young]) is young
    assert both.status(Format.CC) == "legal"
    assert both.status(Format.SAGE) == "banned"
    assert both.status(Format.LL) == "banned"
    assert not both.ll_restricted
    assert combine([adult, replace(young, ll_restricted=True)]).ll_restricted


def test_living_legend_lists_ban_and_restrict() -> None:
    data = _data(
        ll_banned=[
            {"name": "Common Card"},
            {"name": "Young Hero"},
            {"name": "Ball Lightning", "pitch": 3},
        ],
        ll_restricted=[{"name": "Snapback"}, {"name": "Ball Lightning", "pitch": 2}],
    )
    result = decide(FACTS, data)
    assert result["Common Card-0"].ll == "banned"
    assert result["Common Card-0"].cc == "legal"
    assert result["Young Hero-0"].ll == "not legal"
    assert [result[f"Ball Lightning-{p}"].ll for p in (1, 2, 3)] == [
        "legal",
        "legal",
        "banned",
    ]
    restricted = {card_id for card_id, found in result.items() if found.ll_restricted}
    assert restricted == {"Snapback-0", "Ball Lightning-2"}
    assert result["Snapback-0"].ll == "legal"
    every = decide(FACTS, _data(ll_restricted=[{"name": "Ball Lightning"}]))
    assert all(every[f"Ball Lightning-{p}"].ll_restricted for p in (1, 2, 3))


def test_legality_data_round_trip(tmp_path: Path) -> None:
    data = load_legality_data(SAMPLE)
    content = dump_legality_data(data)
    assert content == SAMPLE.read_bytes()  # the sample is written by dump
    assert parse_legality_data(content) == data
    path = tmp_path / "legality.json"
    path.write_bytes(content)
    assert load_legality_data(path) == data


def test_unlisted_products_must_be_undated() -> None:
    data = _data()
    content = json.loads(dump_legality_data(data))
    content["release_dates"]["Gone"] = None
    content["unlisted_products"] = ["Gone"]
    parsed = parse_legality_data(json.dumps(content).encode())
    assert parsed.unlisted_products == ("Gone",)
    for dates in ({"Gone": DAY.isoformat()}, {}):
        content["release_dates"] = dates
        with pytest.raises(LegalityError, match="must have a null release date"):
            parse_legality_data(json.dumps(content).encode())


@pytest.mark.parametrize(
    "content",
    [
        b"[]",
        b'{"policy": {}, "release_dates": {}}',
        b'{"policy": null, "release_dates": {"Set": "31 Jan 2025"}}',
    ],
)
def test_malformed_legality_data_fails(content: bytes) -> None:
    with pytest.raises(LegalityError, match="not in the expected format"):
        parse_legality_data(content)


@pytest.mark.parametrize(
    "missing", [("ll_banned", "ll_restricted"), ("ll_banned",), ("ll_restricted",)]
)
def test_old_legality_file_needs_fetch(missing: tuple[str, ...]) -> None:
    content = json.loads(SAMPLE.read_bytes())
    for field in missing:
        del content["policy"][field]
    with pytest.raises(LegalityError) as info:
        parse_legality_data(json.dumps(content).encode())
    assert str(info.value) == (
        "the legality lists were made before Living Legend support; run "
        "`uv run python scripts/fetch_cards.py` to download the card data again"
    )


def test_old_and_otherwise_malformed_file_keeps_the_format_message() -> None:
    content = json.loads(SAMPLE.read_bytes())
    del content["policy"]["ll_banned"]
    del content["policy"]["benched"]
    with pytest.raises(LegalityError, match="not in the expected format"):
        parse_legality_data(json.dumps(content).encode())


def test_policy_lists_are_strict() -> None:
    with pytest.raises(ValueError, match="pitch"):
        PolicyLists.model_validate_json(
            '{"special_use_promos": [], "living_legends": [], "benched": [],'
            ' "cc_banned": [{"name": "X", "pitch": 4}], "sage_banned": [],'
            ' "ll_banned": [], "ll_restricted": []}'
        )


@pytest.mark.slow
def test_rarities_are_known(downloaded_raw_cards: tuple[RawCard, ...]) -> None:
    """A new rarity warns here: decide with the owner whether it is SAGE legal (``SAGE_RARITIES``)."""
    unknown: dict[str, tuple[str, ...]] = {}
    for raw in downloaded_raw_cards:
        for rarity in raw.rarities - KNOWN_RARITIES:
            unknown[rarity] = (*unknown.get(rarity, ()), raw.front.name)
    warn_unreviewed(UnreviewedTerms(rarities=unknown))


@pytest.mark.slow
def test_downloaded_release_dates(
    pinned_card_db: CardDatabase, downloaded_raw_cards: tuple[RawCard, ...]
) -> None:
    """Real release dates (owner 2026-11-17: unknown date + notice).

    A card whose products the vault's products list doesn't name at all fails
    here, so a local run shows it (the fetch only prints a notice; CI has no
    card data). Every other card's date is what its products give: ``None``
    only when none is dated.
    """
    assert pinned_card_db.version is not None
    folder = DEFAULT_DATA_DIR / pinned_card_db.version
    data = load_legality_data(folder / LEGALITY_FILE)
    unlisted = set(data.unlisted_products)
    only_unlisted = []
    for raw in downloaded_raw_cards:
        assert raw.product_names <= data.release_dates.keys(), raw.card_id
        if raw.product_names <= unlisted:
            only_unlisted.append(raw.card_id)
        dated = [data.release_dates[name] for name in raw.product_names]
        if all(date is None for date in dated):
            continue
        assert release_date(raw.product_names, data.release_dates) in dated
    assert not only_unlisted, (
        f"cards only in products the vault doesn't list: {only_unlisted}"
    )
    for card in pinned_card_db:
        assert (card.release_date is None) is not card.released_by(dt.date.max)


NOT_LEGAL_PROMO_HEROES = (
    "Brutus, Summa Rudis",
    "Ruu'di, Gem Keeper",
    "Taipanis, Dracai of Judgement",
    "Theryon, Magister of Justice",
)
"""Special use promo heroes: legal in neither format (owner-verified)."""


def _downloaded_policy(db: CardDatabase) -> PolicyLists:
    """Return the policy lists of the downloaded card data ``db`` was loaded from."""
    assert db.version is not None
    return load_legality_data(DEFAULT_DATA_DIR / db.version / LEGALITY_FILE).policy


@pytest.mark.slow
def test_downloaded_legality_invariants(pinned_card_db: CardDatabase) -> None:
    """The real lists and rules (the data changes: invariants, no exact counts)."""
    policy = _downloaded_policy(pinned_card_db)
    assert policy.special_use_promos
    assert policy.living_legends
    assert policy.cc_banned
    assert policy.sage_banned
    for legend in policy.living_legends:
        (hero,) = pinned_card_db.by_name(
            PAGE_NAME_ALIASES.get(legend.hero, legend.hero)
        )
        assert hero.living_legend
        assert not hero.legality[Format.CC]
        for weapon in legend.weapons:
            assert not any(
                card.legality[Format.CC] for card in pinned_card_db.by_name(weapon)
            )
    for name in NOT_LEGAL_PROMO_HEROES:
        (hero,) = pinned_card_db.by_name(name)
        assert not any(hero.legality.values()), name
    for card in pinned_card_db:
        if card.is_hero and not card.is_back_face:
            young = "young" in card.types
            assert not (young and card.legality[Format.CC]), card.key
            assert not (not young and card.legality[Format.SAGE]), card.key
        assert not (card.living_legend and not card.is_hero), card.key


NEVER_LEGAL_HERO_NAMES = (
    "The Librarian, Magister of History",
    "Bolfar, Bear Hands",
    "Genis Wotchuneed",
    "Kavdaen, Trader of Skins",
    "Squizzy & Floof",
    "Ruu'di, Gem Keeper",
)
"""Heroes issue #94 names (Pit-Fighter, Adjudicator, Merchant)."""


@pytest.mark.slow
def test_downloaded_never_legal_heroes(pinned_card_db: CardDatabase) -> None:
    """Real data (#94): no such hero is legal in any format."""
    heroes = [
        card
        for card in pinned_card_db
        if card.is_hero and not card.is_back_face and card.types & NOT_LEGAL_HERO_TYPES
    ]
    for hero in heroes:
        assert not any(hero.legality.values()), hero.key
    assert {word for hero in heroes for word in hero.types} >= NOT_LEGAL_HERO_TYPES
    assert {hero.key.name for hero in heroes} >= set(NEVER_LEGAL_HERO_NAMES)


@pytest.mark.slow
def test_downloaded_never_legal_cards(pinned_card_db: CardDatabase) -> None:
    """Real data (#94): every listed card exists and is legal nowhere."""
    for entry in NOT_LEGAL_CARDS:
        cards = [
            card
            for card in pinned_card_db.by_name(entry.name)
            if entry.pitch is None or card.key.pitch == entry.pitch
        ]
        assert cards, entry
        for card in cards:
            assert not any(card.legality.values()), card.key


@pytest.mark.slow
def test_downloaded_living_legend_format(pinned_card_db: CardDatabase) -> None:
    """LL: adult heroes only, every CC-legal hero, the Living Legends."""
    heroes = [c for c in pinned_card_db if c.is_hero and not c.is_back_face]
    for hero in heroes:
        if hero.legality[Format.LL]:
            assert "young" not in hero.types, hero.key
        if hero.legality[Format.CC]:
            assert hero.legality[Format.LL], hero.key
    legends = [hero for hero in heroes if hero.living_legend]
    assert legends
    assert all(hero.legality[Format.LL] for hero in legends)


@pytest.mark.slow
def test_downloaded_living_legend_lists(pinned_card_db: CardDatabase) -> None:
    """LL has banned and restricted cards; restricted ones are legal, not banned."""
    policy = _downloaded_policy(pinned_card_db)
    assert policy.ll_banned
    assert policy.ll_restricted
    restricted = [card for card in pinned_card_db if card.restricted.get(Format.LL)]
    assert restricted
    for card in restricted:
        assert card.legality[Format.LL], card.key
        assert not card.banned[Format.LL], card.key


@pytest.mark.slow
def test_downloaded_lists_apply(pinned_card_db: CardDatabase) -> None:
    """Promos are not legal; ban lists and benched heroes ban (real data)."""
    policy = _downloaded_policy(pinned_card_db)
    for name in policy.special_use_promos:
        for card in pinned_card_db.by_name(PAGE_NAME_ALIASES.get(name, name)):
            assert not any(card.legality.values()), card.key
    bans = [(Format.CC, entry) for entry in policy.cc_banned]
    bans += [(Format.SAGE, entry) for entry in policy.sage_banned]
    bans += [(Format.LL, entry) for entry in policy.ll_banned]
    for fmt, entry in bans:
        cards = pinned_card_db.by_name(entry.name)
        for card in cards:
            if entry.pitch is None or card.key.pitch == entry.pitch:
                # Banned, unless not legal anyway (a CC-banned young hero).
                assert card.banned[fmt] or not card.legality[fmt], card.key
    for name in policy.benched:
        # The entry is a hero card's name (``Chane``), else a young hero's
        # moniker; only that card is benched, not ``Oscilio, Scion of the
        # Third Age`` for ``Oscilio`` (as in the vault snapshot; owner item).
        heroes = [
            card
            for card in pinned_card_db
            if card.is_hero
            and "young" in card.types
            and card.key.name.split(",", 1)[0] == name
        ]
        exact = [card for card in heroes if card.key.name == name] or heroes
        assert len({card.key.name for card in exact}) == 1, name
        assert all(card.banned[Format.SAGE] for card in exact), name
