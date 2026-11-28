"""Parse Legend Story Studios' card legality policy pages (fabtcg.com).

Two pages (``scripts/fetch_cards.py`` downloads them; nothing here does HTTP):

* the card legality policy (``POLICY_URL``): under the ``Classic
  Constructed`` heading (an ``<h1>``) the "Living Legend Heroes" table (Hero,
  Signature Weapon) and the ``Banned`` list; under ``Silver Age`` the
  "Benched heroes" table (Hero, From, Until) and the ``Banned`` list; under
  ``Living Legend`` the ``Banned`` and ``Restricted`` lists. The other formats
  (Blitz, UPF) and the benched heroes' history are not read;
* the special use promos (``PROMOS_URL``): the list after "The following
  special use promos are not legal ...".

The pages are untrusted data: only their text is read (``html.parser``, no
script runs), and a missing heading, table or list raises ``PolicyPageError``
naming the page and section, so a changed page fails loudly. The result is
``PolicyLists``: names as the pages spell them (curly apostrophes and typos
included); ``cards/legality.py`` matches them to cards. See
``docs/card_data.md``.
"""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Literal, override

from pydantic import BaseModel, ConfigDict

POLICY_URL = "https://fabtcg.com/rules-and-policy-center/card-legality-policy/"
"""LSS's card legality policy page."""

PROMOS_URL = "https://fabtcg.com/rules-and-policy-center/special-use-promos/"
"""LSS's special use promos page."""

POLICY_PAGE = "card legality policy page"
PROMOS_PAGE = "special use promos page"

NO_WEAPON = "\N{EN DASH}"
"""What the Living Legend table writes for a hero without a signature weapon."""

_PITCHES = {"red": 1, "yellow": 2, "blue": 3}
_BAN_PITCH = re.compile(
    r"(?P<name>.+?)\s*\((?P<colors>(?:red|yellow|blue)"
    r"(?:\s*,\s*(?:red|yellow|blue))*)\)",
    re.IGNORECASE,
)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_TEXT_BLOCKS = _HEADINGS | {"p", "summary", "li", "td", "th"}
_LISTS = frozenset({"ul", "ol"})
_SKIPPED = frozenset({"script", "style", "template", "noscript", "svg"})


class PolicyPageError(ValueError):
    """A policy page lacks a section it should have, or a section is malformed."""


class PolicyModel(BaseModel):
    """Base for the parsed lists: strict, frozen, nothing extra."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class BanEntry(PolicyModel):
    """One card of a ban or restricted list: a name and maybe one pitch.

    An item naming several colors (``Name (Red, Blue)``) gives one entry per
    color.
    """

    name: str
    pitch: Literal[1, 2, 3] | None = None


class LivingLegend(PolicyModel):
    """One row of the Living Legend Heroes table: the hero and its weapons."""

    hero: str
    weapons: tuple[str, ...] = ()


class PolicyLists(PolicyModel):
    """What the two policy pages list, as the pages spell the names."""

    special_use_promos: tuple[str, ...]
    living_legends: tuple[LivingLegend, ...]
    cc_banned: tuple[BanEntry, ...]
    benched: tuple[str, ...]
    sage_banned: tuple[BanEntry, ...]
    ll_banned: tuple[BanEntry, ...]
    ll_restricted: tuple[BanEntry, ...]


@dataclass(frozen=True)
class Block:
    """One piece of a page, in document order.

    ``kind`` is a heading tag (``h1`` ... ``h6``), ``p``, ``summary``,
    ``list`` (``items``: the text of each item) or ``table`` (``rows``: the
    text of each cell; a ``<br>`` in a cell is a newline). ``nested`` marks
    a list inside or holding another list: its items are not reliable.
    """

    kind: str
    text: str = ""
    items: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    nested: bool = False


def clean(text: str) -> str:
    """Return ``text`` with spaces collapsed per line and blank lines dropped."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


@dataclass
class _Open:
    """A list or table being read."""

    kind: str
    items: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    nested: bool = False


class _BlockParser(HTMLParser):
    """Turn a page into ``Block``s: headings, paragraphs, lists and tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._text: list[str] | None = None
        self._text_tag = ""
        self._open: list[_Open] = []
        self._skip = 0

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self._skip += 1
        elif tag == "br" and self._text is not None:
            self._text.append("\n")
        elif tag in _LISTS:
            outer = [item for item in self._open if item.kind == "list"]
            for item in outer:
                item.nested = True
            self._open.append(_Open("list", nested=bool(outer)))
        elif tag == "table":
            self._open.append(_Open("table"))
        elif tag == "tr" and self._open and self._open[-1].kind == "table":
            self._open[-1].rows.append([])
        elif tag in _TEXT_BLOCKS and self._text is None:
            self._text = []
            self._text_tag = tag

    @override
    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br" and self._text is not None:
            self._text.append("\n")

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED:
            self._skip = max(0, self._skip - 1)
        elif tag == self._text_tag and self._text is not None:
            self._close_text()
        elif tag in _LISTS and self._open and self._open[-1].kind == "list":
            done = self._open.pop()
            self.blocks.append(
                Block("list", items=tuple(done.items), nested=done.nested)
            )
        elif tag == "table" and self._open and self._open[-1].kind == "table":
            done = self._open.pop()
            rows = tuple(tuple(row) for row in done.rows if row)
            self.blocks.append(Block("table", rows=rows))

    @override
    def handle_data(self, data: str) -> None:
        if self._text is not None and not self._skip:
            self._text.append(data)

    def _close_text(self) -> None:
        text = clean("".join(self._text or ()).replace("\N{NO-BREAK SPACE}", " "))
        tag = self._text_tag
        self._text = None
        self._text_tag = ""
        target = self._open[-1] if self._open else None
        if tag == "li" and target is not None and target.kind == "list":
            target.items.append(text)
        elif tag in {"td", "th"} and target is not None and target.rows:
            target.rows[-1].append(text)
        elif tag not in {"li", "td", "th"}:
            self.blocks.append(Block(tag, text=text))


def page_blocks(html: str) -> list[Block]:
    """Return the blocks of a page in document order."""
    parser = _BlockParser()
    parser.feed(html)
    parser.close()
    return parser.blocks


def _same(text: str, wanted: str) -> bool:
    return " ".join(text.split()).casefold() == wanted.casefold()


def format_section(blocks: list[Block], title: str, page: str) -> list[Block]:
    """Return the blocks under the ``<h1>`` called ``title``, up to the next.

    Raises:
        PolicyPageError: if the page has no such heading.

    """
    starts = [
        index
        for index, block in enumerate(blocks)
        if block.kind == "h1" and _same(block.text, title)
    ]
    if not starts:
        msg = f"{page}: no {title!r} section (an <h1> heading)"
        raise PolicyPageError(msg)
    section: list[Block] = []
    for block in blocks[starts[0] + 1 :]:
        if block.kind == "h1":
            break
        section.append(block)
    return section


def table_with_header(
    section: list[Block], header: tuple[str, ...], where: str
) -> list[tuple[str, ...]]:
    """Return the body rows of the first table whose header is ``header``.

    Header cells compare case-insensitively.

    Raises:
        PolicyPageError: if there is no such table.

    """
    for block in section:
        if block.kind != "table" or not block.rows:
            continue
        first = block.rows[0]
        if len(first) == len(header) and all(
            _same(cell, name) for cell, name in zip(first, header, strict=True)
        ):
            return list(block.rows[1:])
    msg = f"{where}: no table with the columns {', '.join(header)}"
    raise PolicyPageError(msg)


def _under(section: list[Block], index: int) -> list[Block]:
    """Return the blocks after ``section[index]`` up to the next heading."""
    blocks: list[Block] = []
    for block in section[index + 1 :]:
        if block.kind in _HEADINGS:
            break
        blocks.append(block)
    return blocks


def _flat(block: Block, where: str) -> None:
    """Fail on a nested list (its items would be split wrongly).

    Raises:
        PolicyPageError: if ``block`` is a nested list.

    """
    if block.nested:
        msg = f"{where}: a nested list (expected one flat list)"
        raise PolicyPageError(msg)


def _items(block: Block, where: str) -> tuple[str, ...]:
    """Return the items of a list block that we read.

    Raises:
        PolicyPageError: if the list is nested in or holds another list
            (its items would be split wrongly) or is empty.

    """
    _flat(block, where)
    if not block.items or not all(block.items):
        msg = f"{where}: the list is empty or has an empty item"
        raise PolicyPageError(msg)
    return block.items


def banned_list(section: list[Block], where: str) -> tuple[BanEntry, ...]:
    """Return the list under the section's ``Banned`` heading.

    Raises:
        PolicyPageError: see ``_card_list``.

    """
    return _card_list(section, where, "Banned")


def restricted_list(section: list[Block], where: str) -> tuple[BanEntry, ...]:
    """Return the list under the section's ``Restricted`` heading.

    Raises:
        PolicyPageError: see ``_card_list``.

    """
    return _card_list(section, where, "Restricted")


def _card_list(section: list[Block], where: str, title: str) -> tuple[BanEntry, ...]:
    """Return the list under the section's ``title`` heading.

    The blocks up to the next heading must hold exactly one list, or no list
    and "There are no banned cards" ("restricted"): an empty list.

    Raises:
        PolicyPageError: if there is no ``title`` heading; no list under it;
            a table or a second list under it (a changed page); the list is
            nested or empty.

    """
    no_cards = re.compile(rf"\bno\s+{title}\s+cards\b", re.IGNORECASE)
    for index, block in enumerate(section):
        if block.kind in _HEADINGS and _same(block.text, title):
            under = _under(section, index)
            lists = [after for after in under if after.kind in {"list", "table"}]
            none = any(
                after.kind == "p" and no_cards.search(after.text) for after in under
            )
            for found in lists:
                _flat(found, f"{where}, {title}")
            if len(lists) > 1 or (lists and (none or lists[0].kind == "table")):
                msg = f"{where}: the {title} heading has more than one list or a table"
                raise PolicyPageError(msg)
            if lists:
                items = _items(lists[0], f"{where}, {title}")
                return tuple(
                    entry for item in items for entry in ban_entry(item, where)
                )
            if none:
                return ()
            msg = f"{where}: the {title} heading has no list"
            raise PolicyPageError(msg)
    msg = f"{where}: no {title} heading"
    raise PolicyPageError(msg)


def ban_entry(text: str, where: str) -> tuple[BanEntry, ...]:
    """Read one list item: ``Name``, ``Name (Red)`` or ``Name (Yellow, Blue)``.

    Returns one entry per color named; without known colors, one entry with the
    whole text as the name.

    Raises:
        PolicyPageError: if the item is empty.

    """
    if not text:
        msg = f"{where}: an empty ban list item"
        raise PolicyPageError(msg)
    match = _BAN_PITCH.fullmatch(text)
    if match is None:
        return (BanEntry(name=text),)
    return tuple(
        BanEntry.model_validate(
            {"name": match["name"], "pitch": _PITCHES[color.strip().casefold()]}
        )
        for color in match["colors"].split(",")
    )


def _living_legends(section: list[Block]) -> tuple[LivingLegend, ...]:
    where = f"{POLICY_PAGE}, Classic Constructed, Living Legend Heroes"
    rows = table_with_header(section, ("Hero", "Signature Weapon"), where)
    legends: list[LivingLegend] = []
    for row in rows:
        if len(row) != len(("hero", "weapons")) or not row[0]:
            msg = f"{where}: a row is not 'hero, weapon': {list(row)}"
            raise PolicyPageError(msg)
        weapons = tuple(
            line for line in row[1].splitlines() if line.strip() != NO_WEAPON
        )
        legends.append(LivingLegend(hero=row[0].replace("\n", " "), weapons=weapons))
    if not legends:
        msg = f"{where}: the table is empty"
        raise PolicyPageError(msg)
    return tuple(legends)


def _benched(section: list[Block]) -> tuple[str, ...]:
    where = f"{POLICY_PAGE}, Silver Age, Benched heroes"
    rows = table_with_header(section, ("Hero", "From", "Until"), where)
    benched: list[str] = []
    for row in rows:
        hero = row[0].splitlines()[0] if row and row[0] else ""
        if not hero:
            msg = f"{where}: a row has no hero: {list(row)}"
            raise PolicyPageError(msg)
        benched.append(hero)
    return tuple(benched)


def parse_policy_page(html: str) -> dict[str, object]:
    """Read the card legality policy page.

    Returns the ``PolicyLists`` fields it holds: ``living_legends``,
    ``cc_banned``, ``benched``, ``sage_banned``, ``ll_banned`` and
    ``ll_restricted``.

    Raises:
        PolicyPageError: if a section, table or list is missing or malformed.

    """
    blocks = page_blocks(html)
    classic = format_section(blocks, "Classic Constructed", POLICY_PAGE)
    silver = format_section(blocks, "Silver Age", POLICY_PAGE)
    legend = format_section(blocks, "Living Legend", POLICY_PAGE)
    return {
        "living_legends": _living_legends(classic),
        "cc_banned": banned_list(classic, f"{POLICY_PAGE}, Classic Constructed"),
        "benched": _benched(silver),
        "sage_banned": banned_list(silver, f"{POLICY_PAGE}, Silver Age"),
        "ll_banned": banned_list(legend, f"{POLICY_PAGE}, Living Legend"),
        "ll_restricted": restricted_list(legend, f"{POLICY_PAGE}, Living Legend"),
    }


def parse_promos_page(html: str) -> tuple[str, ...]:
    """Read the special use promos page: the names in its list.

    Raises:
        PolicyPageError: if the page has no "special use promos are not
            legal" paragraph followed by a list, or the list is nested or
            empty.

    """
    blocks = page_blocks(html)
    for index, block in enumerate(blocks):
        text = block.text.casefold()
        if block.kind == "p" and "special use promos" in text and "not legal" in text:
            following = blocks[index + 1 : index + 2]
            if following and following[0].kind == "list":
                return _items(following[0], PROMOS_PAGE)
            break
    msg = f"{PROMOS_PAGE}: no list after 'special use promos are not legal'"
    raise PolicyPageError(msg)


def parse_policy(policy_html: str, promos_html: str) -> PolicyLists:
    """Read both pages into ``PolicyLists``.

    Raises:
        PolicyPageError: see ``parse_policy_page`` and ``parse_promos_page``.

    """
    fields = parse_policy_page(policy_html)
    return PolicyLists.model_validate(
        fields | {"special_use_promos": parse_promos_page(promos_html)}
    )
