"""Tests for the tokens a card's text makes or uses (synthetic text)."""

import pytest

from fab_sideboard_companion.cards.tokens import TokenNames, token_slug, token_ways

NAMES = (
    "Gold", "Silver", "Copper", "Might", "Vigor", "Agility", "Runechant",
    "Fealty", "Ponder", "Frailty", "Inertia", "Bloodrot Pox", "Lightning Flow",
    "Graphene Chelicera", "Aether Ashwing", "Ash", "Seismic Surge",
)  # fmt: skip
TOKENS = TokenNames({name: token_slug(name) for name in NAMES}, frozenset({"Ash"}))


def ways(text: str) -> tuple[set[str], set[str]]:
    made, used = token_ways(text, TOKENS)
    return set(made), set(used)


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Gold", "gold"),
        ("Bloodrot Pox", "bloodrot-pox"),
        ("Gate to i'Arathael", "gate-to-iarathael"),
        ("Blasmophet, the Insatiable Hunger", "blasmophet-the-insatiable-hunger"),
    ],
)
def test_token_slug(name: str, slug: str) -> None:
    assert token_slug(name) == slug


@pytest.mark.parametrize(
    ("text", "made"),
    [
        ("Create a Gold token.", {"gold"}),
        ("When this hits, the defending hero creates a Silver token.", {"silver"}),
        ("Create an Agility, Might, and Vigor token.", {"agility", "might", "vigor"}),
        ("If you do, create 2 Runechant tokens.", {"runechant"}),
        (
            (
                "Create a Ponder token under your control and a Bloodrot Pox token "
                "under each opponent's control."
            ),
            {"ponder", "bloodrot-pox"},
        ),
        ("You create a Copper, Silver, and Gold.", {"copper", "silver", "gold"}),
    ],
)
def test_made_by_create(text: str, made: set[str]) -> None:
    assert ways(text) == (made, set())


def test_made_create_that_token_reads_the_previous_sentence() -> None:
    text = "They choose Frailty, Inertia, or Bloodrot Pox. Create that token."
    assert ways(text) == ({"frailty", "inertia", "bloodrot-pox"}, set())
    same = "Choose Frailty or Inertia at random and create that token."
    assert ways(same) == ({"frailty", "inertia"}, set())


def test_made_create_more() -> None:
    assert ways("If you control a Might token, create 3 more.") == ({"might"}, set())


def test_made_repeat_for() -> None:
    text = "Create a Frailty token, then repeat for Inertia and Bloodrot Pox."
    assert ways(text) == ({"frailty", "inertia", "bloodrot-pox"}, set())
    after = "Create a Might token.{br}Then repeat for Vigor and Agility."
    assert ways(after) == ({"might", "vigor", "agility"}, set())
    alone = "Destroy a Gold. Then repeat for Silver."
    assert ways(alone) == (set(), {"gold", "silver"})


def test_made_excludes_sub_phrases() -> None:
    text = "Create a Might token for each Vigor token you control."
    assert ways(text) == ({"might"}, {"vigor"})
    then = "Create a Gold token, then destroy a Silver you control."
    assert ways(then) == ({"gold"}, {"silver"})


@pytest.mark.parametrize(
    ("text", "made", "used"),
    [
        ("Equip a Graphene Chelicera token.", {"graphene-chelicera"}, set()),
        ("This counts as a Gold.", {"gold"}, set()),
        (
            "**Transform** target ash you control into an Aether Ashwing.",
            {"aether-ashwing"},
            {"ash"},
        ),
    ],
)
def test_made_by_other_phrases(text: str, made: set[str], used: set[str]) -> None:
    assert ways(text) == (made, used)


@pytest.mark.parametrize(
    "text",
    [
        "Whenever you create 1 or more Runechants, banish the top card of your deck.",
        "The first time each turn you create a Gold token, draw a card.",
        (
            "If you would create 1 or more Seismic Surge tokens, instead create that "
            "many plus 1."
        ),
        "If you've created a Fealty token this turn, this gets **go again**.",
        "If you create no Silver this way, draw a card.",
    ],
)
def test_create_trigger_is_used(text: str) -> None:
    made, used = ways(text)
    assert not made
    assert used


def test_uses() -> None:
    text = (
        "You may destroy a Gold you control rather than pay this card's {r} cost. "
        "If you control a Vigor token, this gets +1{d}. "
        "This costs {r} less for each Runechant you control."
    )
    assert ways(text) == (set(), {"gold", "vigor", "runechant"})


def test_name_matching() -> None:
    assert ways("Destroy 2 Silvers and all Runechants.") == (
        set(),
        {"silver", "runechant"},
    )
    assert ways("**Lightning Flow** - If you've played a Lightning card.") == (
        set(),
        set(),
    )
    assert ways("Golden Goldmane gets a gold counter.") == (set(), set())
    assert ways("Destroy an ash you control.") == (set(), {"ash"})
    assert ways("You might draw. Mighty.") == (set(), set())


def test_reminder_text_is_ignored() -> None:
    assert ways("**Wager** _(Create a Gold token.)_") == (set(), set())


def test_no_tokens_known() -> None:
    assert token_ways("Create a Gold token.", TokenNames({})) == (
        frozenset(),
        frozenset(),
    )
