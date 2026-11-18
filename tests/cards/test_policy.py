"""Tests for parsing LSS's card legality policy pages (hand-made HTML fixtures)."""

from pathlib import Path

import pytest

from fab_sideboard_companion.cards.legality import load_legality_data
from fab_sideboard_companion.cards.policy import (
    BanEntry,
    LivingLegend,
    PolicyPageError,
    page_blocks,
    parse_policy,
    parse_policy_page,
    parse_promos_page,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
POLICY_HTML = (FIXTURES / "policy" / "card_legality_policy.html").read_text(
    encoding="utf-8"
)
PROMOS_HTML = (FIXTURES / "policy" / "special_use_promos.html").read_text(
    encoding="utf-8"
)


def test_policy_page_parse() -> None:
    """Both pages -> the lists: tables, ban lists with pitches, the promos."""
    policy = parse_policy(POLICY_HTML, PROMOS_HTML)
    assert policy.special_use_promos == ("Fabric of Spring",)
    assert policy.living_legends == (
        LivingLegend(hero="Aurora, Shooting Star"),
        LivingLegend(hero="Dash, Inventor Extraordinaire", weapons=("Nebula Blade",)),
        LivingLegend(hero="Kayo, Armed and Dangerous"),
    )
    assert policy.cc_banned == (BanEntry(name="Ball Lightning"),)
    assert policy.benched == ("Chane", "Briar", "Oldhim", "Oscilio")
    assert policy.sage_banned == (
        BanEntry(name="Aether Flare", pitch=1),
        BanEntry(name="Ball Lightning"),
        BanEntry(name="Sink Below"),
    )
    # The sample legality lists are what these pages say.
    sample = load_legality_data(FIXTURES / "legality_sample.json")
    assert policy == sample.policy


def test_blocks_skip_scripts_and_keep_cell_lines() -> None:
    blocks = page_blocks(POLICY_HTML)
    assert all("notText" not in block.text for block in blocks)
    tables = [block for block in blocks if block.kind == "table"]
    assert tables[1].rows[1] == (
        "Chane",
        "Usurp the Shadow Throne\nSeptember 18, 2026",
        "Set 22\n2027",
    )


def _table_html(rows: str) -> str:
    """Return the policy page with these rows in the Living Legend table."""
    start = POLICY_HTML.index("<tbody>") + len("<tbody>")
    end = POLICY_HTML.index("</tbody>")
    return POLICY_HTML[:start] + rows + POLICY_HTML[end:]


def test_several_weapons_in_one_cell_and_curly_names() -> None:
    html = _table_html(
        "<tr><td>Prism, Awakener of Sol</td><td>Luminaris, Angel&#8217;s Glow<br>"
        "Luminaris, Celestial Fury</td></tr>"
    )
    legends = parse_policy_page(html)["living_legends"]
    assert legends == (
        LivingLegend(
            hero="Prism, Awakener of Sol",
            weapons=(
                "Luminaris, Angel\N{RIGHT SINGLE QUOTATION MARK}s Glow",
                "Luminaris, Celestial Fury",
            ),
        ),
    )


@pytest.mark.parametrize(
    ("text", "entry"),
    [
        ("Golden Tipple (Red)", BanEntry(name="Golden Tipple", pitch=1)),
        ("Bonds of Ancestry (yellow)", BanEntry(name="Bonds of Ancestry", pitch=2)),
        ("Bonds of Ancestry (Blue)", BanEntry(name="Bonds of Ancestry", pitch=3)),
        (
            "Fiddler\N{RIGHT SINGLE QUOTATION MARK}s Green",
            BanEntry(name="Fiddler\N{RIGHT SINGLE QUOTATION MARK}s Green"),
        ),
        (
            "Go Bananas (official events only)",
            BanEntry(name="Go Bananas (official events only)"),
        ),
    ],
)
def test_ban_entries(text: str, entry: BanEntry) -> None:
    html = POLICY_HTML.replace("<li>Ball Lightning</li>", f"<li>{text}</li>", 1)
    assert parse_policy_page(html)["cc_banned"] == (entry,)


def test_no_banned_cards_is_an_empty_list() -> None:
    start = POLICY_HTML.index("<ul", POLICY_HTML.index("in Classic Constructed:"))
    end = POLICY_HTML.index("</ul>", start) + len("</ul>")
    html = POLICY_HTML.replace(
        POLICY_HTML[start:end], "<p>There are no banned cards in CC.</p>", 1
    )
    assert parse_policy_page(html)["cc_banned"] == ()


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            'id="classic">Classic Constructed</h1>',
            'id="classic">Classic</h1>',
            "card legality policy page: no 'Classic Constructed' section",
        ),
        (
            'id="silver-age">Silver Age</h1>',
            'id="silver-age">Silver</h1>',
            "no 'Silver Age' section",
        ),
        (
            "<th>Signature Weapon</th>",
            "<th>Weapon</th>",
            (
                "Classic Constructed, Living Legend Heroes: no table with the "
                "columns Hero, Signature Weapon"
            ),
        ),
        (
            "<th>UNTIL</th>",
            "<th>TO</th>",
            "Silver Age, Benched heroes: no table with the columns Hero, From, Until",
        ),
        (
            '<h3 class="wp-block-heading">Banned</h3>',
            '<h3 class="wp-block-heading">Bans</h3>',
            "Classic Constructed: no Banned heading",
        ),
        (
            "banned in Silver Age:</p>",
            "banned in Silver Age:</p><h3>Next</h3>",
            "Silver Age: the Banned heading has no list",
        ),
        (
            "<li>Aether Flare",
            "</ul><ul><li>Aether Flare",
            "Silver Age: the Banned heading has more than one list or a table",
        ),
        (
            "banned in Silver Age:</p>",
            "banned in Silver Age:</p><ul></ul>",
            "Silver Age: the Banned heading has more than one list or a table",
        ),
        (
            "banned in Silver Age:</p>",
            "banned in Silver Age:</p><table><tr><td>Snapback</td></tr></table>",
            "Silver Age: the Banned heading has more than one list or a table",
        ),
        (
            "banned in Silver Age:</p>",
            "banned in Silver Age:</p><p>There are no banned cards.</p>",
            "Silver Age: the Banned heading has more than one list or a table",
        ),
        (
            "<li>Sink Below</li>",
            "<li>Sink Below<ul><li>Snapback</li></ul></li>",
            "Silver Age, Banned: a nested list",
        ),
        ("<li>Ball Lightning</li>", "<li> </li>", "has an empty item"),
        (
            "<td>Kayo, Armed and Dangerous</td><td>&#8211;</td>",
            "<td>Kayo, Armed and Dangerous</td>",
            "a row is not 'hero, weapon'",
        ),
        ("<td>Chane</td>", "<td></td>", "Benched heroes: a row has no hero"),
    ],
)
def test_changed_policy_page_fails_loudly(old: str, new: str, message: str) -> None:
    assert old in POLICY_HTML
    with pytest.raises(PolicyPageError, match=message):
        parse_policy_page(POLICY_HTML.replace(old, new, 1))


def test_empty_living_legend_table_fails() -> None:
    with pytest.raises(PolicyPageError, match="the table is empty"):
        parse_policy_page(_table_html(""))


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("are not legal", "are fine", "no list"),
        ("<li>Fabric of Spring</li>", "", "the list is empty"),
        ("<li>Fabric of Spring</li>", "<li></li>", "the list is empty or has an empty"),
        ('<ul class="wp-block-list">', "<p>Note</p><ul>", "no list"),
        (
            "<li>Fabric of Spring</li>",
            "<li>Fabric of Spring<ol><li>Hope</li></ol></li>",
            "a nested list",
        ),
    ],
)
def test_changed_promos_page_fails_loudly(old: str, new: str, message: str) -> None:
    assert old in PROMOS_HTML
    with pytest.raises(PolicyPageError, match=f"special use promos page: {message}"):
        parse_promos_page(PROMOS_HTML.replace(old, new, 1))


def test_nested_lists_are_marked() -> None:
    blocks = page_blocks("<ul><li>A<ul><li>B</li></ul></li></ul><ol><li>C</li></ol>")
    assert [(block.kind, block.nested) for block in blocks] == [
        ("list", True),
        ("list", True),
        ("list", False),
    ]


def test_promos_paragraph_at_the_end_of_the_page_fails_loudly() -> None:
    page = "<p>The following special use promos are not legal:</p>"
    with pytest.raises(PolicyPageError, match="special use promos page: no list"):
        parse_promos_page(page)
