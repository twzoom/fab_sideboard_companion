"""Tests for the HTML of the matchup sheets (no Pango: nothing is laid out)."""

import re
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.enums import TurnOrder
from fab_sideboard_companion.pdf.render import render_html
from fab_sideboard_companion.pdf.settings import (
    PageSize,
    PdfPitch,
    PdfSettings,
    SheetField,
)
from fab_sideboard_companion.pdf.sheet import MatchupSheet, SheetLine, TagStat
from tests.pdf.sheets import (
    BLANK,
    BLUE,
    DAGGER,
    INFO,
    PURPLE,
    RED,
    ROBE,
    STAFF,
    TUNIC,
    YELLOW,
)

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from fab_sideboard_companion.domain.cards import CardKey

DEFAULTS = PdfSettings.defaults()
MINUS = "\N{MINUS SIGN}"
SHEETS = (
    replace(
        BLANK,
        hero="Kano",
        turn_order=TurnOrder.SECOND,
        cards_in=(SheetLine(3, BLUE, ""),),
        cards_out=(SheetLine(2, RED, ""), SheetLine(1, YELLOW, "")),
        note="Race.\nKeep arcane barrier up.",
        deck_size=62,
        needs_attention=True,
    ),
    replace(BLANK, hero="Bravo", note="Never block with fewer than two."),
    replace(
        BLANK,
        hero="Dash",
        cards_in=(SheetLine(1, PURPLE, ""), SheetLine(1, ROBE, "chest")),
        note="Only adds.",
    ),
    replace(
        BLANK,
        hero="Katsu",
        equipment_in=(SheetLine(2, DAGGER, "dagger"),),
        equipment_out=(SheetLine(1, STAFF, "staff"),),
        cards_out=(SheetLine(1, RED, ""),),
        note="Block the third card.",
    ),
)
"""A fat deck needing attention, no changes, only adds, equipment and weapons."""
CHANGES = replace(
    BLANK,
    equipment_in=(SheetLine(1, ROBE, "chest"), SheetLine(2, DAGGER, "dagger")),
    cards_in=(SheetLine(3, BLUE, ""),),
    equipment_out=(SheetLine(1, TUNIC, "chest"),),
    cards_out=(SheetLine(1, RED, ""),),
)
_LINE = re.compile(r'<div class="line"><span class="sign">([^<]*)</span>(.*?)</div>')


def _html(*sheets: MatchupSheet, settings: PdfSettings = DEFAULTS) -> str:
    return render_html(sheets, settings, INFO)


def _body(html: str) -> str:
    return html.partition("<body>")[2]


def _lines(html: str) -> list[tuple[str, str]]:
    """Return sign and name (icon and its wrapper removed) of every change line."""
    return [
        (sign, re.sub(r'<svg.*?</svg>|<span class="tail">|</span>$', "", rest))
        for sign, rest in _LINE.findall(html)
    ]


def test_html_snapshot(snapshot: SnapshotAssertion) -> None:
    assert render_html(SHEETS, DEFAULTS, INFO) == snapshot


def test_html_snapshot_dots(snapshot: SnapshotAssertion) -> None:
    settings = DEFAULTS.model_copy(update={"pitch": PdfPitch.DOTS})
    assert render_html(SHEETS, settings, INFO) == snapshot


def test_html_snapshot_number(snapshot: SnapshotAssertion) -> None:
    settings = DEFAULTS.model_copy(update={"pitch": PdfPitch.NUMBER})
    assert render_html(SHEETS, settings, INFO) == snapshot


def test_change_line_order() -> None:
    html = _html(CHANGES)
    assert _lines(html) == [
        ("+1", "Nullrune Robe"),
        ("+2", "Kunai of Retribution"),
        ("+3", "Remembrance (blue)"),
        (f"{MINUS}1", "Spring Tunic"),
        (f"{MINUS}1", "Sink Below (red)"),
    ]
    assert ord(MINUS) == 0x2212
    assert (
        html.index("Remembrance")
        < html.index('<hr class="sep">')
        < html.index("Spring ")
    )
    assert html.count('<hr class="sep">') == 1


@pytest.mark.parametrize(
    "one_side",
    [
        replace(BLANK, cards_in=(SheetLine(1, RED, ""),)),
        replace(BLANK, equipment_out=(SheetLine(1, ROBE, "chest"),)),
    ],
)
def test_separator_only_with_both_sides(one_side: MatchupSheet) -> None:
    html = _html(one_side)
    assert len(_lines(html)) == 1
    assert '<hr class="sep">' not in html


@pytest.mark.parametrize(("font_pt", "icon_pt"), [(6, 11), (9, 11), (14, 14)])
def test_icon_size_follows_the_text_down_to_a_minimum(
    font_pt: int, icon_pt: int
) -> None:
    settings = DEFAULTS.model_copy(update={"font_pt": font_pt})
    html = render_html([BLANK], settings, INFO)
    assert f".icon {{ width: {icon_pt}pt; height: {icon_pt}pt;" in html


def test_icons_follow_equipment_labels() -> None:
    plain = _html(replace(BLANK, cards_in=(SheetLine(1, RED, ""),)))
    assert "<svg" not in plain
    assert 'class="tail"' not in plain
    html = _html(
        replace(
            BLANK,
            cards_in=(SheetLine(1, ROBE, "chest"),),
            equipment_out=(SheetLine(1, TUNIC, "chest"),),
        )
    )
    assert html.count("<svg") == 2
    assert _lines(html) == [("+1", "Nullrune Robe"), (f"{MINUS}1", "Spring Tunic")]
    assert 'Nullrune <span class="tail">Robe<svg class="icon"' in html
    assert html.count("</svg></span></div>") == 2


@pytest.mark.parametrize(
    ("display", "start"),
    [
        (PdfPitch.TEXT, 'Remembrance <span class="tail">(blue)<svg '),
        (
            PdfPitch.DOTS,
            'Remembrance <span class="tail">'
            + '<span class="dot pitch-3"></span>' * 3
            + "<svg ",
        ),
    ],
)
def test_icon_follows_pitch(display: PdfPitch, start: str) -> None:
    settings = DEFAULTS.model_copy(update={"pitch": display})
    html = _html(
        replace(BLANK, cards_in=(SheetLine(2, BLUE, "arms"),)), settings=settings
    )
    assert start in html


@pytest.mark.parametrize("display", list(PdfPitch))
@pytest.mark.parametrize("pitched", [RED, ROBE])
def test_equipment_names_escaped(display: PdfPitch, pitched: CardKey) -> None:
    key = replace(pitched, name="<b>A <i>&B</i>")
    settings = DEFAULTS.model_copy(update={"pitch": display})
    for icon in ("chest", ""):
        body = _body(
            _html(
                replace(BLANK, cards_in=(SheetLine(1, key, icon),)), settings=settings
            )
        )
        assert "<b>" not in body
        assert "<i>" not in body
        assert "&lt;b&gt;A " in body
        assert "&lt;i&gt;&amp;B&lt;/i&gt;" in body


def test_needs_attention_switch() -> None:
    marker = '<span class="attention">NEEDS ATTENTION</span>'
    needs = replace(BLANK, needs_attention=True)
    assert marker in _html(needs)
    off = DEFAULTS.model_copy(update={"needs_attention": False})
    assert "NEEDS ATTENTION" not in _html(needs, settings=off)
    assert marker not in _html(BLANK)


def test_html_escapes_names_and_notes() -> None:
    text = "<b>A & B</b>"
    escaped = "&lt;b&gt;A &amp; B&lt;/b&gt;"
    one = replace(
        BLANK,
        hero=text,
        cards_in=(SheetLine(1, replace(RED, name=text), ""),),
        note=text,
    )
    info = replace(INFO, deck_name=text, hero=text)
    for display in PdfPitch:
        settings = DEFAULTS.model_copy(update={"pitch": display})
        html = render_html([one], settings, info)
        assert "<b>" not in html
        # Deck name, footer hero, hero heading, card name and note.
        assert html.count(escaped) == 5


def test_html_prints_hero_labels() -> None:
    one = replace(BLANK, hero='Big "B" & Co')
    info = replace(INFO, hero="Mario <3")
    html = render_html([one], DEFAULTS, info)
    assert "Big &#34;B&#34; &amp; Co" in _body(html)
    assert "Mario &lt;3" in html


def test_hidden_fields_left_out() -> None:
    settings = DEFAULTS.model_copy(
        update={"fields": frozenset(), "needs_attention": False, "footer": False}
    )
    body = _body(render_html(SHEETS, settings, INFO))
    text = re.sub(r"<[^>]*>", " ", body).split()
    assert text == [sheet.hero for sheet in SHEETS]


def test_hidden_card_or_equipment_lines() -> None:
    cards = DEFAULTS.model_copy(update={"fields": frozenset({SheetField.CARDS})})
    html = _html(CHANGES, settings=cards)
    assert [name for _, name in _lines(html)] == [
        "Remembrance (blue)",
        "Sink Below (red)",
    ]
    equipment = DEFAULTS.model_copy(
        update={"fields": frozenset({SheetField.EQUIPMENT})}
    )
    assert len(_lines(_html(CHANGES, settings=equipment))) == 3


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({SheetField.DECK_SIZE}, "Deck 62"),
        ({SheetField.TURN_ORDER, SheetField.DECK_SIZE}, "Go Second · Deck 62"),
        ({SheetField.TURN_ORDER}, "Go Second"),
    ],
)
def test_meta_line_joins_visible_parts(fields: set[SheetField], expected: str) -> None:
    settings = DEFAULTS.model_copy(update={"fields": frozenset(fields)})
    one = replace(BLANK, turn_order=TurnOrder.SECOND, deck_size=62)
    assert f'<div class="meta">{expected}</div>' in _html(one, settings=settings)


@pytest.mark.parametrize(
    ("order", "words"),
    [
        (TurnOrder.FIRST, "Go First"),
        (TurnOrder.SECOND, "Go Second"),
        (TurnOrder.NO_PREFERENCE, "No Preference"),
    ],
)
def test_turn_order_wording(order: TurnOrder, words: str) -> None:
    one = replace(BLANK, turn_order=order)
    assert f'<div class="meta">{words} · Deck 60</div>' in _html(one)
    variant = replace(one, preference=True)
    assert f'<div class="meta">Prefer: {words} · Deck 60</div>' in _html(variant)


def test_footer_switch() -> None:
    on = _html(BLANK)
    assert '<div class="footer">Test Deck · Test Hero</div>' in on
    assert "@bottom-left" in on
    assert "Printed 2026-11-25" in on
    off = _html(BLANK, settings=DEFAULTS.model_copy(update={"footer": False}))
    assert 'class="footer"' not in off
    assert "@bottom-" not in off
    assert "Test Deck" not in off


def test_long_class_only_on_given_indexes() -> None:
    sheets = [BLANK, BLANK, BLANK]
    html = render_html(sheets, DEFAULTS, INFO, long={1})
    assert re.findall(r"<article [^>]*>", html) == [
        '<article class="matchup" id="m0">',
        '<article class="matchup long" id="m1">',
        '<article class="matchup" id="m2">',
    ]
    assert "matchup long" not in _body(_html(*sheets))


def test_body_prints_at_the_font_size() -> None:
    assert "font-size: 8.0pt; color: #111" in _html(BLANK)
    html = render_html([BLANK], DEFAULTS.model_copy(update={"font_pt": 7.25}), INFO)
    assert "font-size: 7.25pt; color: #111" in html
    assert "8.0pt" not in html


@pytest.mark.parametrize("page_size", list(PageSize))
def test_page_size_css(page_size: PageSize) -> None:
    settings = DEFAULTS.model_copy(update={"page_size": page_size})
    assert f"size: {page_size.value};" in _html(BLANK, settings=settings)


STATS = (
    TagStat("go again", 18, 30),
    TagStat("core", 0, 0),
)
STATS_LINE = '<div class="stats">go again: 18 (30%) · core: 0 (0%)</div>'
_BRAVO_BODY = """
<div class="footer">Test Deck · Test Hero</div>
<main class="sheet">
<article class="matchup" id="m0">
<h2>Bravo</h2>
<div class="meta">Go First · Deck 60</div>
<div class="none">No changes</div>
<div class="note">Never block with fewer than two.</div>
<div id="e0"></div>
</article>
</main>
</body>
</html>"""
"""The body of the snapshots' Bravo sheet as rendered before statistics."""


def test_stats_line_below_turn_order() -> None:
    one = replace(CHANGES, stats=STATS, note="Race.")
    body = _body(_html(one))
    meta = '<div class="meta">Go First · Deck 60</div>'
    assert f'{meta}\n{STATS_LINE}\n<div class="line">' in body
    assert body.index(STATS_LINE) < body.index('<div class="note">Race.</div>')
    assert body.count('class="stats"') == 1


def test_whitespace_only_note_prints_nothing() -> None:
    blank = replace(BLANK, note=" \n\t ")
    assert 'class="note"' not in _body(_html(blank))


def test_stats_line_without_note() -> None:
    body = _body(_html(replace(BLANK, stats=STATS)))
    assert body.index(STATS_LINE) < body.index("No changes")
    assert 'class="note"' not in body
    # It prints whatever fields are chosen: below the heading without a meta line.
    settings = DEFAULTS.model_copy(update={"fields": frozenset()})
    hidden = _html(replace(BLANK, stats=STATS), settings=settings)
    assert f"<h2>Hero</h2>\n{STATS_LINE}" in hidden


def test_stats_escaped() -> None:
    html = _html(replace(BLANK, stats=(TagStat("<b>", 1, 2),)))
    assert "<b>" not in html
    assert '<div class="stats">&lt;b&gt;: 1 (2%)</div>' in html


def test_total_stat_prints_without_percent() -> None:
    stats = (
        TagStat("arcane barrier", 3, None),
        TagStat("spellvoid", 1, None, 1),
    )
    html = _html(replace(BLANK, stats=stats))
    assert '<div class="stats">arcane barrier: 3 · spellvoid: 1+X</div>' in html


def test_no_stats_body_unchanged() -> None:
    body = _body(_html(SHEETS[1]))
    assert body == _BRAVO_BODY
    assert 'class="stats"' not in _body(_html(*SHEETS))


def test_target_marker_follows_the_heading() -> None:
    html = _body(_html(replace(BLANK, hero="Wizard", marker="class"), BLANK))
    assert '<h2>Wizard<span class="marker">(class)</span>' in html
    assert html.count('class="marker"') == 1


def test_note_keeps_whitespace() -> None:
    """A typed note keeps its line breaks, blank lines and indentation."""
    note = "Plan:\n\n  - block early\n\tthen race"
    html = _html(replace(BLANK, note=note))
    assert f'<div class="note">{note}</div>' in _body(html)
    assert re.search(r"\.note \{[^}]*white-space: pre-wrap", html)
